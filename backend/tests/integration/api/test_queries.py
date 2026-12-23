"""API de consultas: CRUD, validación, vista previa, permisos por objeto y compartir."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.db.models import AuditEvent
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_connections import _connection
from tests.integration.connectors.test_query import _params, _run
from tests.support.containers import DbParams

AddUser = Callable[..., int]
AddRole = Callable[..., int]

SQL = "SELECT id, nombre, importe FROM consultas.ventas WHERE importe >= :minimo ORDER BY id"
PARAMETROS = [{"name": "minimo", "type": "number", "default": 0}]


@pytest.fixture
def fuente(postgres_db: DbParams) -> Iterator[DbParams]:
    params = _params(postgres_db)
    _run(
        params,
        "DROP SCHEMA IF EXISTS consultas CASCADE",
        "CREATE SCHEMA consultas",
        "CREATE TABLE consultas.ventas (id int8, nombre text, importe numeric(10,2))",
        "INSERT INTO consultas.ventas"
        " SELECT g, 'venta ' || g, g * 10.5 FROM generate_series(1, 30) g",
    )
    yield postgres_db
    _run(params, "DROP SCHEMA consultas CASCADE")


@pytest.fixture
def autor(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    usuario = add_user("autor")
    add_role("Autores", ["queries.create", "connections.manage"], users=[usuario])
    login(client, "autor", USER_PASSWORD)
    return client


@pytest.fixture
def conexion(autor: TestClient, fuente: DbParams) -> dict[str, Any]:
    return _connection(autor, fuente)


def _crear(client: TestClient, conexion_id: int, **extra: Any) -> dict[str, Any]:
    body = {
        "name": "Ventas",
        "connection_id": conexion_id,
        "sql": SQL,
        "parameters": PARAMETROS,
    } | extra
    respuesta = client.post("/api/v1/queries", json=body)
    assert respuesta.status_code == 201, respuesta.text
    datos: dict[str, Any] = respuesta.json()
    return datos


def test_crud_de_consultas(autor: TestClient, conexion: dict[str, Any]) -> None:
    consulta = _crear(
        autor,
        conexion["id"],
        description="Ventas por importe",
        columns=[{"name": "importe", "label": "Importe", "format": "currency:EUR"}],
    )

    assert consulta["owner"]["username"] == "autor"
    assert consulta["connection"] == {
        "id": conexion["id"],
        "name": conexion["name"],
        "engine": "postgresql",
    }
    assert consulta["permissions"] == ["view", "edit", "execute", "download"]
    assert consulta["parameters"][0] | {"name": "minimo", "default": 0} == consulta["parameters"][0]
    assert consulta["columns"] == [
        {
            "name": "importe",
            "type": None,
            "source_type": None,
            "label": "Importe",
            "format": "currency:EUR",
            "description": None,
        }
    ]
    assert [c["name"] for c in autor.get("/api/v1/queries").json()] == ["Ventas"]

    cambio = autor.patch(
        f"/api/v1/queries/{consulta['id']}", json={"name": "Ventas grandes", "description": None}
    )
    assert cambio.status_code == 200, cambio.text
    assert (cambio.json()["name"], cambio.json()["description"]) == ("Ventas grandes", None)
    assert cambio.json()["sql"] == SQL

    repetida = autor.post(
        "/api/v1/queries",
        json={"name": "ventas GRANDES", "connection_id": conexion["id"], "sql": "SELECT 1"},
    )
    assert repetida.status_code == 409
    assert repetida.json()["error"]["code"] == "name_taken"

    en_uso = autor.delete(f"/api/v1/connections/{conexion['id']}")
    assert en_uso.status_code == 409

    assert autor.delete(f"/api/v1/queries/{consulta['id']}").status_code == 204
    assert autor.get(f"/api/v1/queries/{consulta['id']}").status_code == 404


@pytest.mark.parametrize(
    ("sql", "parametros", "codigo"),
    [
        ("DELETE FROM consultas.ventas", [], "invalid_sql"),
        ("SELECT 1; SELECT 2", [], "invalid_sql"),
        ("SELECT * FROM t WHERE a = :sin_declarar", [], "undeclared_parameters"),
    ],
)
def test_rechaza_sql_no_valido(
    autor: TestClient,
    conexion: dict[str, Any],
    sql: str,
    parametros: list[dict[str, Any]],
    codigo: str,
) -> None:
    respuesta = autor.post(
        "/api/v1/queries",
        json={"name": "X", "connection_id": conexion["id"], "sql": sql, "parameters": parametros},
    )
    assert respuesta.status_code == 422
    assert respuesta.json()["error"]["code"] == codigo


def test_validar(autor: TestClient, conexion: dict[str, Any]) -> None:
    respuesta = autor.post(
        "/api/v1/queries/validate",
        json={
            "connection_id": conexion["id"],
            "sql": "SELECT * FROM t WHERE a = :a AND b = :b",
            "parameters": [{"name": "a"}, {"name": "c"}],
        },
    ).json()
    assert respuesta == {
        "valid": True,
        "errors": [],
        "placeholders": ["a", "b"],
        "undeclared": ["b"],
        "unused": ["c"],
    }
    mala = autor.post(
        "/api/v1/queries/validate",
        json={"connection_id": conexion["id"], "sql": "SELECT FROM WHERE ("},
    ).json()
    assert mala["valid"] is False
    assert mala["errors"][0]["line"] == 1


def test_vista_previa(autor: TestClient, conexion: dict[str, Any]) -> None:
    respuesta = autor.post(
        "/api/v1/queries/preview",
        json={
            "connection_id": conexion["id"],
            "sql": SQL,
            "parameters": PARAMETROS,
            "values": {"minimo": "100"},
            "limit": 5,
        },
    )
    assert respuesta.status_code == 200, respuesta.text
    datos = respuesta.json()
    assert datos["columns"] == [
        {"name": "id", "type": "integer", "source_type": "int8"},
        {"name": "nombre", "type": "string", "source_type": "text"},
        {"name": "importe", "type": "decimal", "source_type": "numeric(10,2)"},
    ]
    assert datos["rows"][0] == [10, "venta 10", "105.00"]
    assert (datos["row_count"], datos["truncated"], datos["limit"]) == (5, True, 5)

    eventos = autor.get("/api/v1/audit/events", params={"action": "query.preview"})
    assert eventos.status_code == 403  # el autor no ve la auditoría; se comprueba abajo


def test_vista_previa_errores(
    autor: TestClient, conexion: dict[str, Any], add_user: AddUser, new_client: Any
) -> None:
    base = {"connection_id": conexion["id"], "parameters": PARAMETROS}
    sin_valor = autor.post(
        "/api/v1/queries/preview",
        json=base | {"sql": SQL, "parameters": [{"name": "minimo", "type": "integer"}]},
    )
    assert sin_valor.status_code == 422
    assert sin_valor.json()["error"]["code"] == "invalid_parameter"
    assert sin_valor.json()["error"]["detail"] == {"parameter": "minimo"}

    fuente = autor.post(
        "/api/v1/queries/preview",
        json=base | {"sql": "SELECT * FROM consultas.no_existe WHERE 1 = :minimo"},
    )
    assert fuente.status_code == 502
    assert "no_existe" in fuente.json()["error"]["message"]

    escritura = autor.post(
        "/api/v1/queries/preview", json=base | {"sql": "DELETE FROM consultas.ventas"}
    )
    assert escritura.status_code == 422

    add_user("auditora", is_superuser=True)
    auditora = new_client()
    login(auditora, "auditora", USER_PASSWORD)
    eventos = auditora.get(
        "/api/v1/audit/events", params={"action": "query.preview", "result": "failure"}
    ).json()
    assert eventos["total"] == 1
    assert "no_existe" in eventos["items"][0]["detail"]["error"]


def test_permisos_por_objeto_y_compartir(
    autor: TestClient,
    conexion: dict[str, Any],
    add_user: AddUser,
    add_role: AddRole,
    new_client: Callable[[], TestClient],
) -> None:
    consulta = _crear(autor, conexion["id"])
    qid = consulta["id"]
    lector_id = add_user("lector")
    editor_id = add_user("editor")
    lectores = add_role("Lectores", users=[lector_id])
    editores = add_role("Editores", users=[editor_id])
    lector, editor = new_client(), new_client()
    login(lector, "lector", USER_PASSWORD)
    login(editor, "editor", USER_PASSWORD)

    # Sin permisos: ni aparece ni se revela que existe.
    assert lector.get("/api/v1/queries").json() == []
    assert lector.get(f"/api/v1/queries/{qid}").status_code == 404
    assert lector.get(f"/api/v1/sharing/query/{qid}").status_code == 404
    assert lector.post("/api/v1/queries", json={}).status_code in {403, 422}

    # El propietario (sin roles.manage) comparte.
    compartir = autor.get(f"/api/v1/sharing/query/{qid}").json()
    assert {r["name"] for r in compartir["roles"]} >= {"Lectores", "Editores"}
    assert compartir["grants"] == []
    r = autor.put(f"/api/v1/sharing/query/{qid}/roles/{lectores}", json={"permissions": ["view"]})
    assert r.status_code == 200, r.text
    autor.put(f"/api/v1/sharing/query/{qid}/roles/{editores}", json={"permissions": ["edit"]})
    grants = autor.get(f"/api/v1/sharing/query/{qid}").json()["grants"]
    assert grants == [
        {"role_id": editores, "role_name": "Editores", "permissions": ["edit"]},
        {"role_id": lectores, "role_name": "Lectores", "permissions": ["view"]},
    ]

    # El lector ve pero no modifica, ni previsualiza, ni comparte.
    assert [c["id"] for c in lector.get("/api/v1/queries").json()] == [qid]
    assert lector.get(f"/api/v1/queries/{qid}").json()["permissions"] == ["view"]
    assert lector.patch(f"/api/v1/queries/{qid}", json={"name": "X"}).status_code == 403
    assert lector.get(f"/api/v1/sharing/query/{qid}").status_code == 403
    previa = {
        "connection_id": conexion["id"],
        "sql": SQL,
        "parameters": PARAMETROS,
        "query_id": qid,
    }
    assert lector.post("/api/v1/queries/preview", json=previa).status_code == 403

    # El editor modifica y previsualiza su consulta, pero no contra otra conexión ni la cambia.
    cambio_sql = editor.patch(f"/api/v1/queries/{qid}", json={"sql": "SELECT 1 AS uno"})
    assert cambio_sql.status_code == 200
    assert editor.post("/api/v1/queries/preview", json=previa).status_code == 200
    otra = autor.post(
        "/api/v1/connections",
        json={
            "name": "Otra",
            "server_id": conexion["server"]["id"],
            "credential_id": conexion["credential"]["id"],
        },
    ).json()
    a_otra = editor.post("/api/v1/queries/preview", json=previa | {"connection_id": otra["id"]})
    assert a_otra.status_code == 403
    cambio = editor.patch(f"/api/v1/queries/{qid}", json={"connection_id": otra["id"]})
    assert cambio.status_code == 403

    # Nadie concede más de lo que tiene; el editor puede compartir lo que tiene.
    ok = editor.put(f"/api/v1/sharing/query/{qid}/roles/{lectores}", json={"permissions": ["edit"]})
    assert ok.status_code == 200
    lector_solo = add_role("Solo ver", users=[lector_id])
    assert (
        lector.put(
            f"/api/v1/sharing/query/{qid}/roles/{lector_solo}", json={"permissions": ["edit"]}
        ).status_code
        == 200
    )  # ahora el lector edita
    assert (
        editor.put(
            f"/api/v1/sharing/query/{qid}/roles/999999", json={"permissions": ["view"]}
        ).status_code
        == 404
    )

    # Al borrar la consulta se borran sus permisos.
    assert autor.delete(f"/api/v1/queries/{qid}").status_code == 204
    assert editor.get("/api/v1/queries").json() == []
    assert autor.get(f"/api/v1/sharing/query/{qid}").status_code == 404


def test_compartir_tipos_de_objeto_no_validos(autor: TestClient) -> None:
    assert autor.get("/api/v1/sharing/otro/1").status_code == 422
    assert autor.get("/api/v1/sharing/query/1").status_code == 404


def test_versiones_diferencias_y_restaurar(
    autor: TestClient,
    conexion: dict[str, Any],
    migrated_engine: Engine,
) -> None:
    consulta = _crear(autor, conexion["id"])
    url = f"/api/v1/queries/{consulta['id']}"
    assert consulta["version"] == 1

    # Solo la ejecución bajo demanda: no es parte de la definición.
    assert autor.patch(url, json={"on_demand": True}).json()["version"] == 1
    # Guardar sin cambios tampoco crea versión.
    assert autor.patch(url, json={"sql": SQL, "parameters": PARAMETROS}).json()["version"] == 1

    nuevo_sql = SQL.replace(">=", ">")
    cambio = autor.patch(url, json={"sql": nuevo_sql, "description": "Solo mayores"})
    assert cambio.json()["version"] == 2

    versiones = autor.get(f"{url}/versions").json()
    assert [(v["version"], v["changes"], v["current"]) for v in versiones] == [
        (2, ["description", "sql"], True),
        (1, [], False),
    ]
    assert versiones[0]["created_by"] == "autor"

    v1 = autor.get(f"{url}/versions/1").json()
    assert (v1["sql"], v1["description"]) == (SQL, None)
    assert v1["connection"] == {"id": conexion["id"], "name": conexion["name"], "exists": True}
    assert v1["parameters"][0]["name"] == "minimo"
    assert autor.get(f"{url}/versions/9").status_code == 404

    restaurada = autor.post(f"{url}/versions/1/restore")
    assert restaurada.status_code == 200, restaurada.text
    assert (restaurada.json()["version"], restaurada.json()["sql"]) == (3, SQL)
    assert restaurada.json()["description"] is None
    ultima = autor.get(f"{url}/versions").json()[0]
    assert (ultima["version"], ultima["restored_from"], ultima["changes"]) == (
        3,
        1,
        ["description", "sql"],
    )
    # Restaurar la definición actual no crea otra versión.
    assert autor.post(f"{url}/versions/3/restore").json()["version"] == 3

    with Session(migrated_engine) as db:
        acciones = db.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.object_id == str(consulta["id"]))
            .order_by(AuditEvent.id)
        ).all()
    assert "query.restore" in acciones


def test_versiones_permisos(
    autor: TestClient, conexion: dict[str, Any], add_user: AddUser, add_role: AddRole
) -> None:
    consulta = _crear(autor, conexion["id"])
    url = f"/api/v1/queries/{consulta['id']}"
    autor.patch(url, json={"description": "otra"})
    lector = add_user("lector")
    rol = add_role("Lectores", [], users=[lector])
    compartir = autor.put(
        f"/api/v1/sharing/query/{consulta['id']}/roles/{rol}", json={"permissions": ["view"]}
    )
    assert compartir.status_code == 200, compartir.text
    login(autor, "lector", USER_PASSWORD)
    assert len(autor.get(f"{url}/versions").json()) == 2
    assert autor.get(f"{url}/versions/1").status_code == 200
    assert autor.post(f"{url}/versions/1/restore").status_code == 403
