"""Apariencia (#96): API pública, administración, imágenes, exportación e importación."""

from __future__ import annotations

import base64
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.db.models import AuditEvent
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.unit.test_appearance import PNG, SVG, valladolid

pytestmark = pytest.mark.integration

AddUser = Callable[..., int]
AddRole = Callable[..., int]


@pytest.fixture
def admin(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    add_role("Comunicación", ["appearance.manage"], users=[add_user("diseno")])
    login(client, "diseno", USER_PASSWORD)
    return client


def _audit(engine: Engine) -> list[tuple[str, dict[str, object] | None]]:
    with Session(engine) as db:
        events = db.scalars(
            select(AuditEvent).where(AuditEvent.action.like("appearance.%")).order_by(AuditEvent.id)
        )
        return [(e.action, e.detail) for e in events]


def test_sin_configurar_devuelve_los_valores_por_defecto_sin_sesion(client: TestClient) -> None:
    response = client.get("/api/v1/appearance")

    assert response.status_code == 200
    body = response.json()
    assert body["app_name"] == "Cuadro de mando"
    assert body["colors"]["light"]["marca"] == "#1971c2"
    assert body["colors"]["dark"]["texto-secundario"] == "#a6a7ab"
    assert body["images"] == {"logo_light": None, "logo_dark": None, "favicon": None}
    etag = response.headers["etag"]
    assert client.get("/api/v1/appearance", headers={"If-None-Match": etag}).status_code == 304


def test_solo_quien_tiene_el_permiso_la_cambia(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    assert client.put("/api/v1/appearance", json={}).status_code == 401
    add_role("Sistemas", ["connections.manage", "roles.manage"], users=[add_user("sistemas")])
    login(client, "sistemas", USER_PASSWORD)

    assert client.put("/api/v1/appearance", json={}).status_code == 403
    assert client.get("/api/v1/appearance/export").status_code == 403


def test_guarda_la_configuracion_y_la_audita(admin: TestClient, migrated_engine: Engine) -> None:
    response = admin.put("/api/v1/appearance", json=valladolid())

    assert response.status_code == 200, response.text
    assert response.json()["organization"] == "Ayuntamiento de Valladolid"
    publica = admin.get("/api/v1/appearance").json()
    assert publica["colors"]["light"]["marca"] == "#980046"
    assert publica["header"] == "brand"
    assert publica["subtitle"] == "Cuadros de mando y explotación de información"
    [(action, detail)] = _audit(migrated_engine)
    assert action == "appearance.update"
    assert detail is not None
    assert "colors.light.marca" in detail["changed"]  # type: ignore[operator]
    assert "app_name" not in detail["changed"]  # type: ignore[operator]

    assert admin.delete("/api/v1/appearance").json()["colors"]["light"]["marca"] == "#1971c2"
    assert admin.get("/api/v1/appearance").json()["organization"] is None
    assert [a for a, _ in _audit(migrated_engine)] == ["appearance.update", "appearance.reset"]


def test_rechaza_colores_sin_contraste(admin: TestClient) -> None:
    config = valladolid()
    config["colors"]["light"]["texto-secundario"] = "#999999"  # type: ignore[index]

    response = admin.put("/api/v1/appearance", json=config)

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "insufficient_contrast"
    assert {
        "scheme": "light",
        "color": "texto-secundario",
        "background": "fondo",
        "ratio": 2.85,
        "minimum": 4.5,
    } in error["detail"]
    assert admin.get("/api/v1/appearance").json()["app_name"] == "Cuadro de mando"


def test_rechaza_campos_desconocidos(admin: TestClient) -> None:
    response = admin.put("/api/v1/appearance", json={"logo": "x"})
    assert response.status_code == 422


def test_imagenes(admin: TestClient, new_client: Callable[[], TestClient]) -> None:
    response = admin.put(
        "/api/v1/appearance/images/logo_dark",
        files={"file": ("escudo.png", SVG, "image/png")},  # el tipo sale del contenido
    )
    assert response.status_code == 200, response.text
    sha = response.json()["images"]["logo_dark"]
    assert sha
    assert len(sha) == 64

    anonimo = new_client()
    image = anonimo.get("/api/v1/appearance/images/logo_dark")
    assert image.status_code == 200
    assert image.content == SVG
    assert image.headers["content-type"] == "image/svg+xml"
    assert image.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in image.headers["content-security-policy"]
    cached = anonimo.get(
        "/api/v1/appearance/images/logo_dark", headers={"If-None-Match": image.headers["etag"]}
    )
    assert cached.status_code == 304
    assert anonimo.get("/api/v1/appearance/images/favicon").status_code == 404

    rechazada = admin.put(
        "/api/v1/appearance/images/favicon", files={"file": ("x.svg", b"<svg onload='x()'/>")}
    )
    assert rechazada.status_code == 422
    assert rechazada.json()["error"]["code"] == "invalid_image"

    assert admin.delete("/api/v1/appearance/images/logo_dark").json()["images"]["logo_dark"] is None
    assert anonimo.get("/api/v1/appearance/images/logo_dark").status_code == 404


def test_exportar_e_importar(admin: TestClient, migrated_engine: Engine) -> None:
    admin.put("/api/v1/appearance", json={"app_name": "Datos municipales"})
    admin.put("/api/v1/appearance/images/favicon", files={"file": ("f.png", PNG)})

    exportado = admin.get("/api/v1/appearance/export").json()
    assert exportado["app_name"] == "Datos municipales"
    assert base64.b64decode(exportado["images"]["favicon"]["data"]) == PNG
    assert exportado["images"]["logo_light"] is None

    admin.delete("/api/v1/appearance")
    admin.delete("/api/v1/appearance/images/favicon")
    importado = admin.post("/api/v1/appearance/import", json=exportado)
    assert importado.status_code == 200, importado.text
    assert importado.json()["app_name"] == "Datos municipales"
    assert importado.json()["images"]["favicon"] is not None

    # Solo la configuración (el JSON de la documentación): las imágenes no se tocan.
    assert admin.post("/api/v1/appearance/import", json=valladolid()).status_code == 200
    actual = admin.get("/api/v1/appearance").json()
    assert actual["organization"] == "Ayuntamiento de Valladolid"
    assert actual["images"]["favicon"] is not None
    actions = [a for a, _ in _audit(migrated_engine)]
    assert actions.count("appearance.import") == 2


def test_importar_valida_todo_antes_de_guardar(admin: TestClient) -> None:
    config = valladolid() | {"images": {"logo_light": {"content_type": "image/png", "data": "%%%"}}}
    response = admin.post("/api/v1/appearance/import", json=config)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_image"
    assert admin.get("/api/v1/appearance").json()["organization"] is None
