"""Cuadros de mando: CRUD, permisos, borrador y publicación, revisiones, duplicado y datos de los
componentes con filtros globales y seguridad de filas."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.db.models import AuditEvent
from tests.integration.api.conftest import USER_PASSWORD, login

AddUser = Callable[..., int]
AddRole = Callable[..., int]
NewClient = Callable[[], TestClient]

VENTAS: dict[str, Any] = {
    "name": "Ventas",
    "columns": [
        {"name": "id", "type": "integer"},
        {"name": "provincia", "label": "Provincia"},
        {"name": "fecha", "type": "date"},
        {"name": "importe", "type": "number"},
    ],
    "key_columns": ["id"],
}
FILAS = [
    (1, "Valencia", "2026-03-01", 100),
    (2, "Valencia", "2026-03-15", 50),
    (3, "Alicante", "2026-03-20", 30),
    (4, "Alicante", "2026-04-02", 7),
    (5, "Castellón", "2026-02-10", 1000),
]


@pytest.fixture
def ventas(client: TestClient, add_user: AddUser, add_role: AddRole) -> dict[str, Any]:
    """Tabla interna con su dataset; ``client`` queda con la sesión del autor (crea tablas y
    cuadros de mando)."""
    return create_ventas(client, add_user, add_role)


def create_ventas(client: TestClient, add_user: AddUser, add_role: AddRole) -> dict[str, Any]:
    add_role("Autores", ["tables.manage", "dashboards.create"], users=[add_user("autora")])
    login(client, "autora", USER_PASSWORD)
    respuesta = client.post("/api/v1/tables", json=VENTAS)
    assert respuesta.status_code == 201, respuesta.text
    tabla: dict[str, Any] = respuesta.json()
    rows = [dict(zip(("id", "provincia", "fecha", "importe"), f, strict=True)) for f in FILAS]
    carga = client.post(f"/api/v1/tables/{tabla['id']}/load", json={"rows": rows})
    assert carga.status_code == 200, carga.text
    return tabla


def _spec(dataset: int) -> dict[str, Any]:
    return {
        "components": [
            {
                "id": "por-provincia",
                "type": "bar",
                "title": "Por provincia",
                "position": {"x": 0, "y": 0, "w": 6, "h": 4},
                "data": {
                    "dataset_id": dataset,
                    "dimensions": ["provincia"],
                    "measures": [
                        {"func": "sum", "column": "importe", "format": "currency:EUR"},
                        {"func": "count", "label": "Ventas"},
                    ],
                    "sort": [{"column": "m0", "desc": True}],
                },
            },
            {"id": "nota", "type": "text", "text": "Datos de prueba", "position": {"x": 6}},
        ],
        "filters": [
            {
                "id": "periodo",
                "label": "Periodo",
                "type": "date_range",
                "targets": [{"component_id": "por-provincia", "column": "fecha"}],
                "default": {"from": "2026-03-01", "to": "2026-03-31"},
            },
            {
                "id": "provincias",
                "label": "Provincias",
                "type": "values",
                "targets": [{"component_id": "por-provincia", "column": "provincia"}],
                "source": {"dataset_id": dataset, "column": "provincia"},
            },
        ],
    }


def _crear(c: TestClient, nombre: str = "Comercial", spec: dict[str, Any] | None = None) -> Any:
    respuesta = c.post("/api/v1/dashboards", json={"name": nombre, "spec": spec or {}})
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


def _datos(c: TestClient, cuadro: int, componente: str, **cuerpo: Any) -> Any:
    respuesta = c.post(f"/api/v1/dashboards/{cuadro}/components/{componente}/data", json=cuerpo)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


def test_crud_borrador_y_publicacion(  # noqa: PLR0917 (fixtures)
    client: TestClient,
    ventas: dict[str, Any],
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
    migrated_engine: Engine,
) -> None:
    cuadro = _crear(client, spec=_spec(ventas["dataset_id"]))
    assert cuadro["revision"] == 1
    assert cuadro["draft"] is True
    assert cuadro["published_at"] is None
    assert cuadro["unpublished_changes"] is True
    assert "edit" in cuadro["permissions"]
    assert len(cuadro["spec"]["components"]) == 2

    nombre_usado = client.post("/api/v1/dashboards", json={"name": "comercial"})
    assert nombre_usado.status_code == 409
    assert nombre_usado.json()["error"]["code"] == "name_taken"

    # Un lector con permiso de ver no ve el borrador hasta que se publica.
    lectores = add_role("Lectores", users=[add_user("lector")])
    compartir = client.put(
        f"/api/v1/sharing/dashboard/{cuadro['id']}/roles/{lectores}",
        json={"permissions": ["view"]},
    )
    assert compartir.status_code == 200, compartir.text
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)
    assert lector.get("/api/v1/dashboards").json() == []
    assert lector.get(f"/api/v1/dashboards/{cuadro['id']}").status_code == 404

    publicado = client.post(f"/api/v1/dashboards/{cuadro['id']}/publish")
    assert publicado.status_code == 200
    assert publicado.json()["published_at"] is not None
    assert publicado.json()["unpublished_changes"] is False

    # Cambios en el borrador: el lector sigue viendo la versión publicada.
    cambio = client.put(
        f"/api/v1/dashboards/{cuadro['id']}",
        json={
            "name": "Comercial",
            "description": "Nuevo",
            "spec": _spec(ventas["dataset_id"]) | {"components": [], "filters": []},
            "revision": 1,
        },
    )
    assert cambio.status_code == 200, cambio.text
    assert cambio.json()["revision"] == 2
    assert cambio.json()["unpublished_changes"] is True
    [resumen] = lector.get("/api/v1/dashboards").json()
    assert resumen["name"] == "Comercial"
    assert resumen["permissions"] == ["view"]
    visto = lector.get(f"/api/v1/dashboards/{cuadro['id']}", params={"draft": True}).json()
    assert visto["draft"] is False
    assert len(visto["spec"]["components"]) == 2
    assert (
        client.get(f"/api/v1/dashboards/{cuadro['id']}?draft=true").json()["spec"]["components"]
        == []
    )

    # El lector no edita, ni publica, ni borra.
    assert lector.post(f"/api/v1/dashboards/{cuadro['id']}/publish").status_code == 403
    assert lector.delete(f"/api/v1/dashboards/{cuadro['id']}").status_code == 403
    # Ni crea, sin dashboards.create.
    assert lector.post("/api/v1/dashboards", json={"name": "Mío"}).status_code == 403

    # Retirar la publicación lo oculta de nuevo.
    client.post(f"/api/v1/dashboards/{cuadro['id']}/unpublish")
    assert lector.get("/api/v1/dashboards").json() == []

    assert client.delete(f"/api/v1/dashboards/{cuadro['id']}").status_code == 204
    assert client.get(f"/api/v1/dashboards/{cuadro['id']}").status_code == 404

    with Session(migrated_engine) as db:
        acciones = list(
            db.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.object_type == "dashboard")
                .order_by(AuditEvent.id)
            )
        )
    assert acciones == [
        "dashboard.create",
        "object.share",
        "dashboard.publish",
        "dashboard.update",
        "dashboard.view",  # el lector; el borrador del autor no se audita
        "dashboard.unpublish",
        "dashboard.delete",
    ]


def test_conflicto_de_revision_y_validacion(
    client: TestClient,
    ventas: dict[str, Any],
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
) -> None:
    cuadro = _crear(client)
    cuerpo = {"name": "Comercial", "spec": _spec(ventas["dataset_id"]), "revision": 1}
    assert client.put(f"/api/v1/dashboards/{cuadro['id']}", json=cuerpo).status_code == 200
    conflicto = client.put(f"/api/v1/dashboards/{cuadro['id']}", json=cuerpo)
    assert conflicto.status_code == 409
    assert conflicto.json()["error"]["code"] == "revision_conflict"
    assert conflicto.json()["error"]["detail"] == {"revision": 2}

    # Especificación no válida: 422 de validación.
    malo = cuerpo | {"revision": 2, "spec": {"components": [{"id": "x", "type": "pie"}]}}
    assert client.put(f"/api/v1/dashboards/{cuadro['id']}", json=malo).status_code == 422

    # Datasets que el autor no puede ver (o que no existen): 422 invalid_spec.
    ajeno = cuerpo | {"revision": 2, "spec": _spec(999_999)}
    respuesta = client.put(f"/api/v1/dashboards/{cuadro['id']}", json=ajeno)
    assert respuesta.status_code == 422
    assert respuesta.json()["error"]["code"] == "invalid_spec"

    add_role("Otros autores", ["dashboards.create"], users=[add_user("otro")])
    otro = new_client()
    login(otro, "otro", USER_PASSWORD)
    sin_ver = otro.post(
        "/api/v1/dashboards", json={"name": "Copia", "spec": _spec(ventas["dataset_id"])}
    )
    assert sin_ver.status_code == 422
    assert sin_ver.json()["error"]["code"] == "invalid_spec"
    # Ni lo ve, ni lo modifica.
    assert otro.get(f"/api/v1/dashboards/{cuadro['id']}").status_code == 404
    assert otro.put(f"/api/v1/dashboards/{cuadro['id']}", json=cuerpo).status_code == 404


def test_duplicar(
    client: TestClient,
    ventas: dict[str, Any],
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
) -> None:
    cuadro = _crear(client, spec=_spec(ventas["dataset_id"]))
    copia = client.post(f"/api/v1/dashboards/{cuadro['id']}/duplicate", json={"name": "Copia"})
    assert copia.status_code == 201, copia.text
    assert copia.json()["spec"] == cuadro["spec"]
    assert copia.json()["published_at"] is None
    repetido = client.post(f"/api/v1/dashboards/{cuadro['id']}/duplicate", json={"name": "Copia"})
    assert repetido.status_code == 409

    # Quien solo ve la versión publicada la duplica como suya, si puede crear.
    client.post(f"/api/v1/dashboards/{cuadro['id']}/publish")
    client.put(
        f"/api/v1/dashboards/{cuadro['id']}",
        json={"name": "Comercial", "spec": {}, "revision": cuadro["revision"]},
    )
    rol = add_role("Analistas", ["dashboards.create"], users=[add_user("analista")])
    client.put(
        f"/api/v1/sharing/dashboard/{cuadro['id']}/roles/{rol}", json={"permissions": ["view"]}
    )
    analista = new_client()
    login(analista, "analista", USER_PASSWORD)
    suya = analista.post(f"/api/v1/dashboards/{cuadro['id']}/duplicate", json={"name": "Mía"})
    assert suya.status_code == 201, suya.text
    assert len(suya.json()["spec"]["components"]) == 2  # la publicada, no el borrador vacío
    assert suya.json()["owner"]["username"] == "analista"
    assert set(suya.json()["permissions"]) >= {"view", "edit"}


def test_datos_de_componentes(
    client: TestClient,
    ventas: dict[str, Any],
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
) -> None:
    dataset = ventas["dataset_id"]
    cuadro = _crear(client, spec=_spec(dataset))

    # Valores iniciales: marzo de 2026.
    datos = _datos(client, cuadro["id"], "por-provincia", draft=False)
    assert [(c["name"], c["label"]) for c in datos["columns"]] == [
        ("provincia", "Provincia"),
        ("m0", "sum importe"),
        ("m1", "Ventas"),
    ]
    assert datos["columns"][1]["format"] == "currency:EUR"
    assert datos["rows"] == [["Valencia", 150, 2], ["Alicante", 30, 1]]

    # Valores del visor: sin fechas y solo dos provincias.
    datos = _datos(
        client,
        cuadro["id"],
        "por-provincia",
        values={"periodo": None, "provincias": ["Alicante", "Castellón"]},
    )
    assert datos["rows"] == [["Castellón", 1000, 1], ["Alicante", 37, 2]]

    # Atajos de fecha: ninguna venta en el último año completo.
    datos = _datos(
        client, cuadro["id"], "por-provincia", values={"periodo": {"preset": "last_year"}}
    )
    assert datos["rows"] == []

    malo = client.post(
        f"/api/v1/dashboards/{cuadro['id']}/components/por-provincia/data",
        json={"values": {"periodo": {"preset": "nunca"}}},
    )
    assert malo.status_code == 422
    assert (
        client.post(f"/api/v1/dashboards/{cuadro['id']}/components/nota/data", json={}).status_code
        == 422
    )
    assert (
        client.post(f"/api/v1/dashboards/{cuadro['id']}/components/otro/data", json={}).status_code
        == 404
    )

    # Vista previa de un componente sin guardar.
    previa = client.post(
        "/api/v1/dashboards/preview",
        json={
            "component": {
                "id": "total",
                "type": "kpi",
                "data": {"dataset_id": dataset, "measures": [{"func": "sum", "column": "importe"}]},
            }
        },
    )
    assert previa.status_code == 200, previa.text
    assert previa.json()["rows"] == [[1187]]

    # Un lector con seguridad de filas solo ve su provincia, aunque el cuadro sea el mismo.
    lectores = add_role("Lectores", users=[add_user("lector")])
    for tipo, objeto in (("dashboard", cuadro["id"]), ("table", ventas["id"])):
        client.put(
            f"/api/v1/sharing/{tipo}/{objeto}/roles/{lectores}", json={"permissions": ["view"]}
        )
    client.post(f"/api/v1/dashboards/{cuadro['id']}/publish")
    seguridad = client.put(
        f"/api/v1/datasets/{dataset}/security",
        json={
            "row_security": True,
            "rules": [
                {
                    "role_id": lectores,
                    "column": "provincia",
                    "source": "fixed",
                    "values": ["Alicante"],
                }
            ],
        },
    )
    assert seguridad.status_code == 200, seguridad.text
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)
    datos = _datos(lector, cuadro["id"], "por-provincia", values={"periodo": None})
    assert datos["rows"] == [["Alicante", 37, 2]]
    # El borrador es solo para quien edita: el lector recibe la versión publicada.
    assert _datos(lector, cuadro["id"], "por-provincia", draft=True)["rows"] == [
        ["Alicante", 30, 1]
    ]

    # Sin permiso sobre el dataset, el cuadro se ve pero sus datos no.
    client.put(f"/api/v1/sharing/table/{ventas['id']}/roles/{lectores}", json={"permissions": []})
    sin_dataset = lector.post(
        f"/api/v1/dashboards/{cuadro['id']}/components/por-provincia/data", json={}
    )
    assert sin_dataset.status_code == 404


def test_esquema(client: TestClient, ventas: dict[str, Any]) -> None:
    esquema = client.get("/api/v1/dashboards/schema")
    assert esquema.status_code == 200
    assert "components" in esquema.json()["properties"]


def _opciones(c: TestClient, url: str, **kwargs: Any) -> Any:
    respuesta = c.post(url, **kwargs) if "json" in kwargs else c.get(url, **kwargs)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


def test_opciones_de_filtros(
    client: TestClient,
    ventas: dict[str, Any],
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
) -> None:
    dataset = ventas["dataset_id"]
    cuadro = _crear(client, spec=_spec(dataset))
    url = f"/api/v1/dashboards/{cuadro['id']}/filters/provincias/values"

    # Valores distintos de la columna del dataset, ordenados; la búsqueda ignora mayúsculas.
    opciones = _opciones(client, url, params={"draft": True})
    assert opciones == {
        "options": [
            {"value": "Alicante", "label": None},
            {"value": "Castellón", "label": None},
            {"value": "Valencia", "label": None},
        ],
        "value_type": "string",
        "truncated": False,
    }
    buscadas = _opciones(client, url, params={"draft": True, "q": "LL"})
    assert [o["value"] for o in buscadas["options"]] == ["Castellón"]

    # Errores: el filtro no existe o no tiene lista de valores.
    base = f"/api/v1/dashboards/{cuadro['id']}/filters"
    assert client.get(f"{base}/otro/values", params={"draft": True}).status_code == 404
    assert client.get(f"{base}/periodo/values", params={"draft": True}).status_code == 422

    # Editor: un origen sin guardar, de una tabla interna con etiqueta; o de un número.
    tabla = _opciones(
        client,
        "/api/v1/dashboards/filter-values",
        json={
            "source": {"table_id": ventas["id"], "value_column": "id", "label_column": "provincia"},
            "q": "a",
        },
    )
    assert tabla["value_type"] == "integer"
    assert [(o["value"], o["label"]) for o in tabla["options"]] == [
        (3, "Alicante"),
        (4, "Alicante"),
        (5, "Castellón"),
        (1, "Valencia"),
        (2, "Valencia"),
    ]
    importes = _opciones(
        client,
        "/api/v1/dashboards/filter-values",
        json={"source": {"dataset_id": dataset, "column": "importe"}, "q": "00"},
    )
    assert [o["value"] for o in importes["options"]] == [100, 1000]
    mala = client.post(
        "/api/v1/dashboards/filter-values",
        json={"source": {"table_id": ventas["id"], "value_column": "nada"}},
    )
    assert mala.status_code == 422

    # Un lector con seguridad de filas solo ve las opciones de sus filas.
    lectores = add_role("Lectores", users=[add_user("lector")])
    for tipo, objeto in (("dashboard", cuadro["id"]), ("table", ventas["id"])):
        client.put(
            f"/api/v1/sharing/{tipo}/{objeto}/roles/{lectores}", json={"permissions": ["view"]}
        )
    client.post(f"/api/v1/dashboards/{cuadro['id']}/publish")
    client.put(
        f"/api/v1/datasets/{dataset}/security",
        json={
            "row_security": True,
            "rules": [
                {
                    "role_id": lectores,
                    "column": "provincia",
                    "source": "fixed",
                    "values": ["Alicante"],
                }
            ],
        },
    )
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)
    assert [o["value"] for o in _opciones(lector, url)["options"]] == ["Alicante"]


def test_exportar_componente(  # noqa: PLR0917 (fixtures)
    client: TestClient,
    ventas: dict[str, Any],
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
    migrated_engine: Engine,
) -> None:
    cuadro = _crear(client, spec=_spec(ventas["dataset_id"]))
    url = f"/api/v1/dashboards/{cuadro['id']}/components/por-provincia/export"

    csv = client.post(
        url, params={"draft": True}, json={"format": "csv", "csv_delimiter": ";", "values": {}}
    )
    assert csv.status_code == 200, csv.text
    assert csv.headers["x-row-count"] == "2"
    assert "comercial-por-provincia-" in csv.headers["content-disposition"]
    # Etiquetas de las columnas y los datos con los filtros iniciales (marzo).
    assert csv.content.decode("utf-8-sig").splitlines() == [
        "Provincia;sum importe;Ventas",
        "Valencia;150.0;2",
        "Alicante;30.0;1",
    ]

    filtrado = client.post(
        url,
        params={"draft": True},
        json={"format": "json", "values": {"periodo": None, "provincias": ["Castellón"]}},
    )
    assert filtrado.json() == [{"provincia": "Castellón", "m0": 1000, "m1": 1}]

    excel = client.post(url, params={"draft": True}, json={"format": "xlsx"})
    assert excel.status_code == 200
    assert excel.content[:2] == b"PK"

    texto = client.post(
        f"/api/v1/dashboards/{cuadro['id']}/components/nota/export",
        params={"draft": True},
        json={"format": "csv"},
    )
    assert texto.status_code == 422

    with Session(migrated_engine) as db:
        eventos = db.scalars(
            select(AuditEvent).where(AuditEvent.action == "dashboard.export")
        ).all()
    assert [e.detail for e in eventos] == [
        {"component": "por-provincia", "format": f, "rows": n}
        for f, n in (("csv", 2), ("json", 1), ("xlsx", 2))
    ]

    # Quien solo puede ver el dataset ve el cuadro, pero no descarga sus datos.
    lectores = add_role("Lectores", users=[add_user("lector")])
    for tipo, objeto in (("dashboard", cuadro["id"]), ("table", ventas["id"])):
        client.put(
            f"/api/v1/sharing/{tipo}/{objeto}/roles/{lectores}", json={"permissions": ["view"]}
        )
    client.post(f"/api/v1/dashboards/{cuadro['id']}/publish")
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)
    assert lector.post(url, json={"format": "csv"}).status_code in {403, 404}
    client.put(
        f"/api/v1/sharing/table/{ventas['id']}/roles/{lectores}",
        json={"permissions": ["view", "download"]},
    )
    assert lector.post(url, json={"format": "csv"}).status_code == 200
