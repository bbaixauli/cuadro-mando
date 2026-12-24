"""Bienvenida y destacados de la página de inicio (#121)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from cuadro_mando.db.models import AuditEvent, HomeFeatured
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_dashboards import create_ventas

AddUser = Callable[..., int]
AddRole = Callable[..., int]
NewClient = Callable[[], TestClient]

BIENVENIDA = {
    "text": "Bienvenidos.\nLos datos se actualizan cada noche.",
    "links": [{"label": "Soporte", "url": "https://intranet.example.org/soporte"}],
}


def _destacados(c: TestClient) -> list[str]:
    respuesta = c.get("/api/v1/me/home")
    assert respuesta.status_code == 200, respuesta.text
    return [f["name"] for f in respuesta.json()["featured"]]


def test_bienvenida_y_destacados_por_rol(
    client: TestClient,
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
    migrated_engine: Engine,
) -> None:
    ventas: dict[str, Any] = create_ventas(client, add_user, add_role)
    publico = client.post("/api/v1/dashboards", json={"name": "Padrón", "spec": {}}).json()
    direccion = client.post("/api/v1/dashboards", json={"name": "Dirección", "spec": {}}).json()
    for cuadro in (publico, direccion):
        assert client.post(f"/api/v1/dashboards/{cuadro['id']}/publish").status_code == 200

    lectores = add_role("Lectores", users=[add_user("lector")])
    directivos = add_role("Directivos", users=[add_user("directora")])
    for cuadro, rol in ((publico, lectores), (publico, directivos), (direccion, directivos)):
        compartir = f"/api/v1/sharing/dashboard/{cuadro['id']}/roles/{rol}"
        assert client.put(compartir, json={"permissions": ["view"]}).status_code == 200

    # Solo con «Configurar la apariencia».
    assert client.get("/api/v1/home-settings").status_code == 403
    add_role("Imagen", ["appearance.manage"], users=[add_user("disenadora")])
    admin = new_client()
    login(admin, "disenadora", USER_PASSWORD)
    vacio = admin.get("/api/v1/home-settings").json()
    assert vacio["welcome"] == {"text": None, "links": []}
    assert vacio["featured"] == []
    assert {r["name"] for r in vacio["roles"]} >= {"Lectores", "Directivos"}

    cuerpo = {
        "welcome": BIENVENIDA,
        "featured": [
            {"object_type": "dashboard", "object_id": direccion["id"], "role_ids": [directivos]},
            {"object_type": "dashboard", "object_id": publico["id"]},
            # Para los lectores, pero no la pueden ver: aviso al guardar y no les sale.
            {"object_type": "table", "object_id": ventas["id"], "role_ids": [lectores]},
        ],
    }
    guardado = admin.put("/api/v1/home-settings", json=cuerpo)
    assert guardado.status_code == 200, guardado.text
    destacados = guardado.json()["featured"]
    assert [(d["name"], d["role_ids"]) for d in destacados] == [
        ("Dirección", [directivos]),
        ("Padrón", []),
        ("Ventas", [lectores]),
    ]
    assert destacados[2]["roles_without_access"] == [lectores]
    assert destacados[0]["roles_without_access"] == []
    with Session(migrated_engine) as db:
        evento = db.scalars(
            select(AuditEvent).where(AuditEvent.action == "appearance.update")
        ).one()
        assert evento.detail is not None
        assert evento.detail["section"] == "home"

    # Cada uno ve los suyos, en orden, y solo lo que puede ver.
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)
    assert _destacados(lector) == ["Padrón"]
    directora = new_client()
    login(directora, "directora", USER_PASSWORD)
    assert _destacados(directora) == ["Dirección", "Padrón"]
    inicio = directora.get("/api/v1/me/home").json()
    assert inicio["welcome"] == BIENVENIDA
    # La autora ve los públicos (y los que puede ver de sus roles: ninguno de los otros).
    assert _destacados(client) == ["Padrón"]

    # La bienvenida no sale en la apariencia pública.
    publica = new_client().get("/api/v1/appearance").json()
    assert "welcome" not in publica
    assert "Bienvenidos" not in str(publica)

    # Al borrar el rol o el objeto, se van sus destacados.
    assert client.delete(f"/api/v1/dashboards/{publico['id']}").status_code == 204
    assert _destacados(directora) == ["Dirección"]
    with Session(migrated_engine) as db, db.begin():
        assert db.scalar(select(func.count()).select_from(HomeFeatured)) == 2


def test_validaciones(
    client: TestClient, add_user: AddUser, add_role: AddRole, new_client: NewClient
) -> None:
    ventas = create_ventas(client, add_user, add_role)
    add_role("Imagen", ["appearance.manage"], users=[add_user("disenadora")])
    admin = new_client()
    login(admin, "disenadora", USER_PASSWORD)

    def put(**cuerpo: Any) -> tuple[int, str]:
        respuesta = admin.put("/api/v1/home-settings", json=cuerpo)
        body = respuesta.json()
        return respuesta.status_code, body.get("error", {}).get("code", "")

    tabla = {"object_type": "table", "object_id": ventas["id"]}
    assert put(featured=[tabla, tabla]) == (422, "duplicate_featured")
    assert put(featured=[{"object_type": "dashboard", "object_id": 999999}]) == (
        422,
        "featured_not_found",
    )
    # El dataset de una tabla no es un dato combinado.
    dataset = {"object_type": "dataset", "object_id": ventas["dataset_id"]}
    assert put(featured=[dataset]) == (422, "featured_not_found")
    assert put(featured=[tabla | {"role_ids": [999999]}]) == (422, "role_not_found")
    enlace = {"label": "Mal", "url": "javascript:alert(1)"}
    assert put(welcome={"links": [enlace]})[0] == 422
    assert put(welcome={"text": "x" * 2001})[0] == 422
    # Vacío: no queda nada guardado.
    assert put(welcome={"text": "  ", "links": []}) == (200, "")
    assert admin.get("/api/v1/me/home").json()["welcome"] is None
