"""Favoritos (#121): marcar y quitar, qué se lista según lo que el usuario puede ver y borrado
junto con el objeto."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from cuadro_mando.db.models import Dataset, DatasetKind, UserFavorite
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_dashboards import create_ventas

AddUser = Callable[..., int]
AddRole = Callable[..., int]
NewClient = Callable[[], TestClient]


def _favoritos(c: TestClient) -> list[tuple[str, str]]:
    respuesta = c.get("/api/v1/favorites")
    assert respuesta.status_code == 200, respuesta.text
    return [(f["object_type"], f["name"]) for f in respuesta.json()]


def _marcas(engine: Engine) -> int:
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(UserFavorite)) or 0


def test_marcar_listar_y_quitar(
    client: TestClient,
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
    migrated_engine: Engine,
) -> None:
    ventas: dict[str, Any] = create_ventas(client, add_user, add_role)
    cuadro = client.post("/api/v1/dashboards", json={"name": "Comercial", "spec": {}}).json()
    with Session(migrated_engine) as db, db.begin():
        combinado = Dataset(
            kind=DatasetKind.COMBINED,
            name="Ventas y objetivos",
            definition={},
            owner_id=cuadro["owner"]["id"],
        )
        db.add(combinado)
        db.flush()
        combinado_id = combinado.id

    assert _favoritos(client) == []
    for tipo, objeto in (
        ("table", ventas["id"]),
        ("dashboard", cuadro["id"]),
        ("dataset", combinado_id),
    ):
        assert client.put(f"/api/v1/favorites/{tipo}/{objeto}").status_code == 204
    # Repetir no duplica.
    assert client.put(f"/api/v1/favorites/table/{ventas['id']}").status_code == 204
    # El cuadro sin publicar lo ve quien lo edita; primero cuadros, luego tablas y combinados.
    assert _favoritos(client) == [
        ("dashboard", "Comercial"),
        ("table", "Ventas"),
        ("dataset", "Ventas y objetivos"),
    ]

    # Solo los datasets combinados: el de una tabla se marca con la tabla.
    assert client.put(f"/api/v1/favorites/dataset/{ventas['dataset_id']}").status_code == 404
    assert client.put("/api/v1/favorites/dashboard/999999").status_code == 404
    assert client.put(f"/api/v1/favorites/role/{cuadro['id']}").status_code == 422

    assert client.delete(f"/api/v1/favorites/table/{ventas['id']}").status_code == 204
    assert client.delete(f"/api/v1/favorites/table/{ventas['id']}").status_code == 204
    assert _favoritos(client) == [("dashboard", "Comercial"), ("dataset", "Ventas y objetivos")]

    # Cada usuario tiene los suyos.
    otro = new_client()
    add_user("otro")
    login(otro, "otro", USER_PASSWORD)
    assert _favoritos(otro) == []


def test_solo_lo_que_se_puede_ver_y_borrado_con_el_objeto(
    client: TestClient,
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
    migrated_engine: Engine,
) -> None:
    create_ventas(client, add_user, add_role)
    cuadro = client.post("/api/v1/dashboards", json={"name": "Comercial", "spec": {}}).json()
    lectores = add_role("Lectores", users=[add_user("lector")])
    compartir = f"/api/v1/sharing/dashboard/{cuadro['id']}/roles/{lectores}"
    assert client.put(compartir, json={"permissions": ["view"]}).status_code == 200
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)

    # Sin publicar, el lector no lo ve: no lo puede marcar.
    marcar = f"/api/v1/favorites/dashboard/{cuadro['id']}"
    assert lector.put(marcar).status_code == 404
    assert client.post(f"/api/v1/dashboards/{cuadro['id']}/publish").status_code == 200
    assert lector.put(marcar).status_code == 204
    assert _favoritos(lector) == [("dashboard", "Comercial")]

    # Si pierde el acceso no se le muestra, pero la marca se conserva.
    assert client.put(compartir, json={"permissions": []}).status_code == 200
    assert _favoritos(lector) == []
    assert _marcas(migrated_engine) == 1
    assert client.put(compartir, json={"permissions": ["view"]}).status_code == 200
    assert _favoritos(lector) == [("dashboard", "Comercial")]

    # Al borrar el cuadro se borran los favoritos de todos.
    assert client.put(marcar).status_code == 204
    assert _marcas(migrated_engine) == 2
    assert client.delete(f"/api/v1/dashboards/{cuadro['id']}").status_code == 204
    assert _marcas(migrated_engine) == 0
