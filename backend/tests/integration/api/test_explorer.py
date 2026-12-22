from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_connections import _connection
from tests.integration.connectors.test_query import _params, _run
from tests.support.containers import DbParams

AddUser = Callable[..., int]
AddRole = Callable[..., int]


@pytest.fixture
def fuente(postgres_db: DbParams) -> Iterator[DbParams]:
    params = _params(postgres_db)
    _run(
        params,
        "DROP SCHEMA IF EXISTS explorador CASCADE",
        "CREATE SCHEMA explorador",
        "CREATE TABLE explorador.clientes (id int8 NOT NULL, nombre text)",
    )
    yield postgres_db
    _run(params, "DROP SCHEMA explorador CASCADE")


@pytest.fixture
def autor(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    """Sesión de alguien que crea consultas (y de quien gestiona conexiones para prepararlas)."""
    usuario = add_user("autor")
    add_role("Autores", ["queries.create", "connections.manage"], users=[usuario])
    login(client, "autor", USER_PASSWORD)
    return client


def _tables(client: TestClient, connection_id: int, **params: Any) -> dict[str, Any]:
    respuesta = client.get(
        f"/api/v1/connections/{connection_id}/schemas/explorador/tables", params=params
    )
    assert respuesta.status_code == 200, respuesta.text
    body: dict[str, Any] = respuesta.json()
    return body


def test_esquemas_tablas_y_columnas(autor: TestClient, fuente: DbParams) -> None:
    conexion = _connection(autor, fuente, default_schema="explorador")

    esquemas = autor.get(f"/api/v1/connections/{conexion['id']}/schemas").json()
    tablas = _tables(autor, conexion["id"])

    assert "explorador" in esquemas["schemas"]
    assert esquemas["default_schema"] == "explorador"
    assert esquemas["engine"] == "postgresql"
    assert tablas["tables"] == [
        {
            "name": "clientes",
            "kind": "table",
            "comment": None,
            "columns": [
                {"name": "id", "type": "bigint", "nullable": False},
                {"name": "nombre", "type": "text", "nullable": True},
            ],
        }
    ]
    assert tablas["truncated"] is False


def test_cache_y_refresco(autor: TestClient, fuente: DbParams) -> None:
    conexion = _connection(autor, fuente)
    primera = _tables(autor, conexion["id"])
    _run(_params(fuente), "CREATE TABLE explorador.pedidos (id int8)")

    cacheada = _tables(autor, conexion["id"])
    refrescada = _tables(autor, conexion["id"], refresh="true")

    assert cacheada == primera
    assert [t["name"] for t in refrescada["tables"]] == ["clientes", "pedidos"]
    assert refrescada["cached_at"] > primera["cached_at"]


def test_cambiar_la_credencial_no_sirve_la_cache_anterior(
    autor: TestClient, fuente: DbParams
) -> None:
    conexion = _connection(autor, fuente)
    _tables(autor, conexion["id"])
    autor.patch(
        f"/api/v1/db-credentials/{conexion['credential']['id']}", json={"password": "incorrecta"}
    )

    respuesta = autor.get(f"/api/v1/connections/{conexion['id']}/schemas/explorador/tables")

    assert respuesta.status_code == 502
    assert respuesta.json()["error"]["code"] == "source_error"


def test_permisos_y_estado(
    client: TestClient,
    add_user: AddUser,
    add_role: AddRole,
    fuente: DbParams,
    new_client: Callable[[], TestClient],
) -> None:
    admin = new_client()
    add_role("DBA", ["connections.manage"], users=[add_user("dba")])
    login(admin, "dba", USER_PASSWORD)
    conexion = _connection(admin, fuente)
    add_user("curioso")
    lector = add_user("lector")
    add_role("Autores", ["queries.create"], users=[lector])

    login(client, "curioso", USER_PASSWORD)
    assert client.get(f"/api/v1/connections/{conexion['id']}/schemas").status_code == 403
    login(client, "lector", USER_PASSWORD)
    assert client.get(f"/api/v1/connections/{conexion['id']}/schemas").status_code == 200
    assert client.get("/api/v1/connections/999999/schemas").status_code == 404
    admin.patch(f"/api/v1/connections/{conexion['id']}", json={"is_active": False})
    inactiva = client.get(f"/api/v1/connections/{conexion['id']}/schemas")
    assert inactiva.status_code == 409
    assert inactiva.json()["error"]["code"] == "connection_inactive"
