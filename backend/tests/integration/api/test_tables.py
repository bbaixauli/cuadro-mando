"""Tablas internas: definición, filas, importación, permisos, dataset y usos en seguridad y
parámetros."""

# ruff: noqa: F811 (las fixtures importadas se usan como parámetros)

from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.config import Settings
from cuadro_mando.db.models import AuditEvent
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_datasets import (  # noqa: F401 (fixtures)
    SQL,
    autor,
    consulta,
    fuente,
)

AddUser = Callable[..., int]
AddRole = Callable[..., int]
NewClient = Callable[[], TestClient]

COLUMNAS: list[dict[str, Any]] = [
    {"name": "codigo", "label": "Código"},
    {"name": "nombre", "required": True},
    {"name": "provincia"},
    {"name": "plazas", "type": "integer"},
]
OFICINAS: dict[str, Any] = {
    "name": "Oficinas",
    "description": "Catálogo de oficinas",
    "columns": COLUMNAS,
    "key_columns": ["codigo"],
}


@pytest.fixture
def settings(settings: Settings) -> Settings:
    tables = settings.tables.model_copy(update={"max_rows": 5, "import_max_bytes": 16 * 1024})
    return settings.model_copy(update={"tables": tables})


@pytest.fixture
def gestor(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    add_role("Gestores de tablas", ["tables.manage"], users=[add_user("gestor")])
    login(client, "gestor", USER_PASSWORD)
    return client


def _crear(c: TestClient, datos: dict[str, Any] = OFICINAS) -> dict[str, Any]:
    respuesta = c.post("/api/v1/tables", json=datos)
    assert respuesta.status_code == 201, respuesta.text
    tabla: dict[str, Any] = respuesta.json()
    return tabla


def _fila(c: TestClient, tabla: int, **valores: Any) -> dict[str, Any]:
    respuesta = c.post(f"/api/v1/tables/{tabla}/rows", json={"values": valores})
    assert respuesta.status_code == 201, respuesta.text
    fila: dict[str, Any] = respuesta.json()
    return fila


def _datos(c: TestClient, dataset: int, **cuerpo: Any) -> list[list[Any]]:
    respuesta = c.post(f"/api/v1/datasets/{dataset}/query", json=cuerpo)
    assert respuesta.status_code == 200, respuesta.text
    filas: list[list[Any]] = respuesta.json()["rows"]
    return filas


def _importar(
    c: TestClient, tabla: int, contenido: bytes, modo: str, nombre: str = "datos.csv"
) -> Any:
    return c.post(
        f"/api/v1/tables/{tabla}/import",
        files={"file": (nombre, contenido)},
        data={"mode": modo},
    )


def test_crud_de_filas_y_dataset(gestor: TestClient, migrated_engine: Engine) -> None:
    tabla = _crear(gestor)
    assert tabla["key_columns"] == ["codigo"]
    assert tabla["columns"][0] == {
        "name": "codigo",
        "type": "string",
        "label": "Código",
        "required": True,
    }
    assert tabla["row_count"] == 0
    assert set(tabla["permissions"]) == {"view", "edit", "execute", "download"}
    url = f"/api/v1/tables/{tabla['id']}"
    assert gestor.post("/api/v1/tables", json=OFICINAS).json()["error"]["code"] == "name_taken"

    v1 = _fila(gestor, tabla["id"], codigo="V1", nombre="Valencia centro", provincia="Valencia")
    _fila(gestor, tabla["id"], codigo="A1", nombre="Alicante", provincia="Alicante", plazas="12")
    repetida = gestor.post(f"{url}/rows", json={"values": {"codigo": "V1", "nombre": "Otra"}})
    assert repetida.status_code == 422
    assert "clave" in repetida.json()["error"]["message"]
    mala = gestor.post(f"{url}/rows", json={"values": {"codigo": "X", "plazas": "muchas"}})
    assert mala.json()["error"]["code"] == "invalid_table_data"
    assert "nombre: es obligatoria" in mala.json()["error"]["message"]

    cambio = gestor.put(
        f"{url}/rows/{v1['id']}",
        json={"values": {"codigo": "V1", "nombre": "Valencia", "plazas": 30}},
    )
    assert cambio.status_code == 200, cambio.text
    assert cambio.json()["values"]["provincia"] is None

    filas = gestor.get(f"{url}/rows").json()
    assert filas["total"] == 2
    assert [f["values"]["codigo"] for f in filas["items"]] == ["V1", "A1"]
    assert gestor.get(f"{url}/rows", params={"q": "alic"}).json()["total"] == 1

    # El dataset se publica con cada cambio y tiene las etiquetas de la tabla.
    detalle = gestor.get(url).json()
    assert detalle["row_count"] == 2
    dataset = gestor.get(f"/api/v1/datasets/{detalle['dataset_id']}").json()
    assert dataset["kind"] == "table"
    assert dataset["table_id"] == tabla["id"]
    assert [(c["name"], c["type"], c["label"]) for c in dataset["columns"]] == [
        ("codigo", "string", "Código"),
        ("nombre", "string", None),
        ("provincia", "string", None),
        ("plazas", "integer", None),
    ]
    assert _datos(gestor, detalle["dataset_id"], sort=[{"column": "codigo"}]) == [
        ["A1", "Alicante", "Alicante", 12],
        ["V1", "Valencia", None, 30],
    ]

    assert gestor.delete(f"{url}/rows/{v1['id']}").status_code == 204
    assert _datos(gestor, detalle["dataset_id"]) == [["A1", "Alicante", "Alicante", 12]]
    # Solo se conservan los últimos snapshots.
    snapshots = gestor.get(f"/api/v1/datasets/{detalle['dataset_id']}/snapshots").json()
    assert len(snapshots) == 2
    assert snapshots[0]["trigger"] == "edit"

    assert gestor.delete(url).status_code == 204
    assert gestor.get(url).status_code == 404
    assert gestor.get(f"/api/v1/datasets/{detalle['dataset_id']}").status_code == 404

    with Session(migrated_engine) as db:
        acciones = db.scalars(
            select(AuditEvent.action).where(AuditEvent.object_type == "table")
        ).all()
    assert {"table.create", "table.rows", "table.delete"} <= set(acciones)


def test_permisos_por_tabla(
    gestor: TestClient, add_user: AddUser, add_role: AddRole, new_client: NewClient
) -> None:
    tabla = _crear(gestor)
    _fila(gestor, tabla["id"], codigo="V1", nombre="Valencia")
    lectores = add_role("Lectores", users=[add_user("lector")])
    add_user("otro")
    lector, otro = new_client(), new_client()
    login(lector, "lector", USER_PASSWORD)
    login(otro, "otro", USER_PASSWORD)
    url = f"/api/v1/tables/{tabla['id']}"

    assert lector.post("/api/v1/tables", json=OFICINAS | {"name": "Mía"}).status_code == 403
    assert lector.get(url).status_code == 404
    assert lector.get("/api/v1/tables").json() == []

    compartir = gestor.put(
        f"/api/v1/sharing/table/{tabla['id']}/roles/{lectores}", json={"permissions": ["view"]}
    )
    assert compartir.status_code == 200, compartir.text
    assert [t["name"] for t in lector.get("/api/v1/tables").json()] == ["Oficinas"]
    assert lector.get(url).json()["permissions"] == ["view"]
    assert lector.get(f"{url}/rows").json()["total"] == 1
    dataset = tabla["dataset_id"]
    assert [d["id"] for d in lector.get("/api/v1/datasets").json()] == [dataset]
    assert _datos(lector, dataset) == [["V1", "Valencia", None, None]]
    # Sin «edit» no modifica, y sin «download» no descarga.
    assert lector.post(f"{url}/rows", json={"values": {"codigo": "X"}}).status_code == 403
    assert lector.put(url, json=OFICINAS).status_code == 403
    assert lector.delete(url).status_code == 403
    assert (
        lector.post(f"/api/v1/datasets/{dataset}/export", json={"format": "csv"}).status_code == 403
    )
    assert otro.get(url).status_code == 404
    assert otro.get(f"/api/v1/datasets/{dataset}").status_code == 404


def test_importacion(gestor: TestClient, migrated_engine: Engine) -> None:
    tabla = _crear(gestor)
    url = f"/api/v1/tables/{tabla['id']}"
    _fila(gestor, tabla["id"], codigo="V1", nombre="Valencia", plazas=10)

    csv = "Código;nombre;plazas\nV1;Valencia centro;11\nA1;Alicante;5\n".encode()
    upsert = _importar(gestor, tabla["id"], csv, "upsert")
    assert upsert.status_code == 200, upsert.text
    assert upsert.json() == {"inserted": 1, "updated": 1, "deleted": 0}

    # «append» con una clave que ya existe: no se importa nada.
    append = _importar(gestor, tabla["id"], b"codigo,nombre\nC1,Castellon\nV1,Repetida\n", "append")
    assert append.status_code == 422
    assert append.json()["error"]["detail"]["errors"] == [
        {"row": 3, "message": "ya existe una fila con esa clave"}
    ]
    assert gestor.get(url).json()["row_count"] == 2

    errores = _importar(
        gestor,
        tabla["id"],
        b"codigo,nombre,plazas\nX1,,3\nX2,Dos,muchas\nX3,Tres,1\nX3,Otra,2\n",
        "replace",
    )
    assert errores.status_code == 422
    detalle = errores.json()["error"]["detail"]["errors"]
    assert [e["row"] for e in detalle] == [2, 3, 5]
    assert "nombre: es obligatoria" in detalle[0]["message"]
    assert "plazas" in detalle[1]["message"]
    assert "repetida" in detalle[2]["message"]
    assert gestor.get(url).json()["row_count"] == 2

    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.append(["codigo", "nombre", "plazas"])
    hoja.append(["M1", "Madrid", 40])
    hoja.append([46001, "Numérico", 1.0])
    buffer = io.BytesIO()
    libro.save(buffer)
    reemplazo = _importar(gestor, tabla["id"], buffer.getvalue(), "replace", "oficinas.xlsx")
    assert reemplazo.status_code == 200, reemplazo.text
    assert reemplazo.json() == {"inserted": 2, "updated": 0, "deleted": 2}
    assert sorted(_datos(gestor, tabla["dataset_id"])) == [
        ["46001", "Numérico", None, 1],
        ["M1", "Madrid", None, 40],
    ]

    # Límites: filas por tabla (5 en estas pruebas) y tamaño del fichero (16 KiB).
    muchas = "codigo,nombre\n" + "".join(f"K{i},N{i}\n" for i in range(4))
    limite = _importar(gestor, tabla["id"], muchas.encode(), "append")
    assert limite.status_code == 422
    assert "máximo es 5" in limite.json()["error"]["message"]
    enorme = _importar(gestor, tabla["id"], b"codigo,nombre\n" + b"x,y\n" * 5000, "replace")
    assert enorme.status_code == 413
    formato = _importar(gestor, tabla["id"], b"%PDF", "replace", "datos.pdf")
    assert formato.json()["error"]["code"] == "invalid_table_data"

    with Session(migrated_engine) as db:
        importaciones = db.scalars(
            select(AuditEvent).where(AuditEvent.action == "table.import")
        ).all()
    assert [e.detail["mode"] for e in importaciones if e.detail] == ["upsert", "replace"]


def test_redefinir(gestor: TestClient) -> None:
    tabla = _crear(gestor)
    url = f"/api/v1/tables/{tabla['id']}"
    _fila(gestor, tabla["id"], codigo="V1", nombre="Valencia", provincia="46")
    _fila(gestor, tabla["id"], codigo="V2", nombre="Valencia", provincia="Valencia")

    # «provincia» como entero no encaja con «Valencia»: no cambia nada.
    columnas = [
        c | ({"type": "integer"} if c["name"] == "provincia" else {}) for c in OFICINAS["columns"]
    ]
    tipo = gestor.put(url, json=OFICINAS | {"columns": columnas})
    assert tipo.status_code == 422
    assert tipo.json()["error"]["detail"]["errors"] == [
        {"row": 2, "message": "provincia: no es un número entero"}
    ]
    # Clave por nombre: se repetiría.
    clave = gestor.put(url, json=OFICINAS | {"key_columns": ["nombre"]})
    assert "clave repetida" in clave.json()["error"]["detail"]["errors"][0]["message"]

    # Quitar «plazas», añadir «activa» y cambiar la clave a (codigo, nombre).
    nuevas = [
        *[c for c in COLUMNAS if c["name"] != "plazas"],
        {"name": "activa", "type": "boolean"},
    ]
    cambio = gestor.put(
        url,
        json={"name": "Sedes", "columns": nuevas, "key_columns": ["codigo", "nombre"]},
    )
    assert cambio.status_code == 200, cambio.text
    assert cambio.json()["name"] == "Sedes"
    assert cambio.json()["description"] is None
    filas = gestor.get(f"{url}/rows").json()["items"]
    assert filas[0]["values"] == {
        "codigo": "V1",
        "nombre": "Valencia",
        "provincia": "46",
        "activa": None,
    }
    dataset = gestor.get(f"/api/v1/datasets/{tabla['dataset_id']}").json()
    assert dataset["name"] == "Sedes"
    assert [c["name"] for c in dataset["columns"]] == ["codigo", "nombre", "provincia", "activa"]


def test_regla_de_fila_con_tabla_de_mapeo(
    gestor: TestClient, add_user: AddUser, add_role: AddRole, new_client: NewClient
) -> None:
    oficinas = _crear(gestor)
    for codigo, provincia in [("V1", "Valencia"), ("V2", "Valencia"), ("A1", "Alicante")]:
        _fila(gestor, oficinas["id"], codigo=codigo, nombre=codigo, provincia=provincia)
    mapa = _crear(
        gestor,
        {
            "name": "Usuarios y provincias",
            "columns": [{"name": "usuario"}, {"name": "provincia"}],
            "key_columns": ["usuario", "provincia"],
        },
    )
    _fila(gestor, mapa["id"], usuario="ANA", provincia="Valencia")
    _fila(gestor, mapa["id"], usuario="luis", provincia="Alicante")
    _fila(gestor, mapa["id"], usuario="luis", provincia="Valencia")
    lectores = add_role("Lectores", users=[add_user(u) for u in ("ana", "luis", "eva")])
    gestor.put(
        f"/api/v1/sharing/table/{oficinas['id']}/roles/{lectores}", json={"permissions": ["view"]}
    )
    dataset = oficinas["dataset_id"]
    regla = {
        "column": "provincia",
        "source": "table",
        "table_id": mapa["id"],
        "table_match_column": "usuario",
        "table_value_column": "provincia",
    }
    seguridad = gestor.put(
        f"/api/v1/datasets/{dataset}/security", json={"row_security": True, "rules": [regla]}
    )
    assert seguridad.status_code == 200, seguridad.text
    guardada = seguridad.json()
    assert guardada["rules"][0] | {"id": 0} == regla | {
        "id": 0,
        "role_id": None,
        "attribute": None,
        "values": None,
    }
    assert {t["name"] for t in guardada["tables"]} == {"Oficinas", "Usuarios y provincias"}

    vistas = {}
    for usuario in ("ana", "luis", "eva"):
        c = new_client()
        login(c, usuario, USER_PASSWORD)
        vistas[usuario] = sorted(f[0] for f in _datos(c, dataset))
    # ana coincide sin distinguir mayúsculas; eva no está en el mapa: no ve nada.
    assert vistas == {"ana": ["V1", "V2"], "luis": ["A1", "V1", "V2"], "eva": []}

    # La tabla de mapeo no se puede borrar ni perder sus columnas mientras la use una regla.
    borrar = gestor.delete(f"/api/v1/tables/{mapa['id']}")
    assert borrar.status_code == 409
    assert borrar.json()["error"]["code"] == "table_in_use"
    quitar = gestor.put(
        f"/api/v1/tables/{mapa['id']}",
        json={
            "name": "Usuarios y provincias",
            "columns": [{"name": "usuario"}],
            "key_columns": ["usuario"],
        },
    )
    assert quitar.json()["error"]["code"] == "table_in_use"
    # Validación de la regla.
    mala = gestor.put(
        f"/api/v1/datasets/{dataset}/security",
        json={"row_security": True, "rules": [regla | {"table_value_column": "otra"}]},
    )
    assert mala.status_code == 422
    assert "no tiene la columna otra" in mala.json()["error"]["message"]
    incompleta = gestor.put(
        f"/api/v1/datasets/{dataset}/security",
        json={"row_security": True, "rules": [regla | {"table_id": None}]},
    )
    assert incompleta.status_code == 422


def test_parametro_con_valores_de_tabla(
    autor: TestClient, consulta: dict[str, Any], add_role: AddRole, fuente: Any
) -> None:
    yo = autor.get("/api/v1/auth/me").json()["user"]["id"]
    add_role("Tablas", ["tables.manage"], users=[yo])
    provincias = _crear(
        autor,
        {
            "name": "Provincias",
            "columns": [{"name": "nombre"}, {"name": "codigo", "type": "integer"}],
            "key_columns": ["nombre"],
        },
    )
    for nombre, codigo in [("Valencia", 46), ("Alicante", 3)]:
        _fila(autor, provincias["id"], nombre=nombre, codigo=codigo)
    parametro = {
        "name": "provincia",
        "type": "string",
        "choices_from": {
            "table_id": provincias["id"],
            "value_column": "nombre",
            "label_column": "codigo",
        },
    }
    sql = SQL.replace(":minimo", ":minimo AND provincia = :provincia")
    url = f"/api/v1/queries/{consulta['id']}"
    cambio = autor.patch(
        url,
        json={"sql": sql, "parameters": [*consulta["parameters"], parametro]},
    )
    assert cambio.status_code == 200, cambio.text
    leido = cambio.json()["parameters"][1]
    assert leido["choices"] == [
        {"value": "Valencia", "label": "46"},
        {"value": "Alicante", "label": "3"},
    ]
    # Al guardar de nuevo lo leído, las opciones siguen saliendo de la tabla.
    _fila(autor, provincias["id"], nombre="Castellón", codigo=12)
    otra = autor.patch(url, json={"parameters": cambio.json()["parameters"]}).json()
    assert [c["value"] for c in otra["parameters"][1]["choices"]] == [
        "Valencia",
        "Alicante",
        "Castellón",
    ]

    conexion = consulta["connection"]["id"]
    base = {"connection_id": conexion, "sql": sql, "parameters": [parametro], "limit": 5}
    base["parameters"] = [{"name": "minimo", "type": "number", "default": 0}, parametro]
    bien = autor.post("/api/v1/queries/preview", json=base | {"values": {"provincia": "Alicante"}})
    assert bien.status_code == 200, bien.text
    assert {f[1] for f in bien.json()["rows"]} == {"Alicante"}
    mal = autor.post("/api/v1/queries/preview", json=base | {"values": {"provincia": "Madrid"}})
    assert mal.status_code == 422
    assert "lista permitida" in mal.json()["error"]["message"]

    inexistente = autor.patch(
        url,
        json={
            "parameters": [
                *consulta["parameters"],
                parametro | {"choices_from": {"table_id": 0, "value_column": "x"}},
            ]
        },
    )
    assert inexistente.status_code == 422
    assert "no existe" in inexistente.json()["error"]["message"]
    columna = autor.patch(
        url,
        json={
            "parameters": [
                *consulta["parameters"],
                parametro
                | {"choices_from": {"table_id": provincias["id"], "value_column": "otra"}},
            ]
        },
    )
    assert "no tiene la columna otra" in columna.json()["error"]["message"]
