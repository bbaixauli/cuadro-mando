from __future__ import annotations

import datetime as dt
from collections.abc import Callable

import pydantic
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, update
from sqlalchemy.orm import Session

from cuadro_mando.auth.errors import PasswordPolicyError
from cuadro_mando.auth.service import ensure_initial_admin
from cuadro_mando.config import Settings
from cuadro_mando.db.engine import session_factory
from cuadro_mando.db.models import User, UserSession
from tests.integration.api.conftest import ADMIN_PASSWORD, USER_PASSWORD, login


def test_login_crea_sesion_con_cookies_seguras(
    client: TestClient, add_user: Callable[..., int]
) -> None:
    add_user("ana")

    response = client.post(
        "/api/v1/auth/login", json={"username": "ANA ", "password": USER_PASSWORD}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["user"]["username"] == "ana"
    cookies = response.headers.get_list("set-cookie")
    sesion = next(c for c in cookies if c.startswith("cm_session="))
    csrf = next(c for c in cookies if c.startswith("cm_csrf="))
    assert "HttpOnly" in sesion
    assert "SameSite=lax" in sesion
    assert "HttpOnly" not in csrf
    assert client.get("/api/v1/auth/me").json()["user"]["username"] == "ana"


def test_credenciales_incorrectas_mismo_mensaje(
    client: TestClient, add_user: Callable[..., int]
) -> None:
    add_user("ana")

    mala = client.post("/api/v1/auth/login", json={"username": "ana", "password": "mala"})
    inexistente = client.post("/api/v1/auth/login", json={"username": "nadie", "password": "x"})

    assert mala.status_code == inexistente.status_code == 401
    assert mala.json()["error"]["message"] == inexistente.json()["error"]["message"]
    assert mala.json()["error"]["code"] == "invalid_credentials"


def test_bloqueo_tras_intentos_fallidos_y_desbloqueo(
    client: TestClient, add_user: Callable[..., int], new_client: Callable[[], TestClient]
) -> None:
    add_user("ana")
    add_user("jefa", is_superuser=True)

    codes = [
        client.post("/api/v1/auth/login", json={"username": "ana", "password": "mala"}).json()[
            "error"
        ]["code"]
        for _ in range(3)
    ]
    correcta = client.post(
        "/api/v1/auth/login", json={"username": "ana", "password": USER_PASSWORD}
    )

    assert codes == ["invalid_credentials", "invalid_credentials", "account_locked"]
    assert correcta.json()["error"]["code"] == "account_locked"

    admin = new_client()
    login(admin, "jefa", USER_PASSWORD)
    ana_id = next(
        u["id"] for u in admin.get("/api/v1/users").json()["items"] if u["username"] == "ana"
    )
    assert admin.post(f"/api/v1/users/{ana_id}/unlock").json()["locked"] is False
    login(client, "ana", USER_PASSWORD)


def test_sin_sesion_responde_401(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_csrf_obligatorio_en_metodos_que_modifican(
    client: TestClient, add_user: Callable[..., int]
) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)
    payload = {"current_password": USER_PASSWORD, "new_password": "Otra-Clave-Valida-1"}

    sin = client.post("/api/v1/auth/password", json=payload, headers={"X-CSRF-Token": ""})
    falso = client.post("/api/v1/auth/password", json=payload, headers={"X-CSRF-Token": "falso"})
    bueno = client.post("/api/v1/auth/password", json=payload)

    assert sin.status_code == falso.status_code == 403
    assert sin.json()["error"]["code"] == "csrf_failed"
    assert bueno.status_code == 204


def test_logout_invalida_la_sesion(client: TestClient, add_user: Callable[..., int]) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)
    cookie = client.cookies.get("cm_session")

    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
    # Reutilizar la cookie antigua tampoco funciona
    client.cookies.set("cm_session", cookie or "")
    assert client.get("/api/v1/auth/me").status_code == 401


def test_sesion_caducada(
    client: TestClient, add_user: Callable[..., int], migrated_engine: Engine
) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)
    with Session(migrated_engine) as db, db.begin():
        db.execute(
            update(UserSession).values(expires_at=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1))
        )

    assert client.get("/api/v1/auth/me").status_code == 401


def test_administrador_inicial_debe_cambiar_la_contrasena(
    settings: Settings,
    migrated_engine: Engine,
    client: TestClient,
    new_client: Callable[[], TestClient],
) -> None:
    settings.auth.initial_admin_password = pydantic.SecretStr(ADMIN_PASSWORD)
    factory = session_factory(migrated_engine)
    assert ensure_initial_admin(factory, settings.auth) is True
    assert ensure_initial_admin(factory, settings.auth) is False  # idempotente

    body = login(client, "admin", ADMIN_PASSWORD)
    otro = new_client()
    login(otro, "admin", ADMIN_PASSWORD)
    assert body["user"]["must_change_password"] is True  # type: ignore[index]
    bloqueado = client.get("/api/v1/users")
    assert bloqueado.status_code == 403
    assert bloqueado.json()["error"]["code"] == "password_change_required"

    debil = client.post(
        "/api/v1/auth/password",
        json={"current_password": ADMIN_PASSWORD, "new_password": "corta"},
    )
    assert debil.status_code == 422
    assert debil.json()["error"]["code"] == "password_policy"
    assert debil.json()["error"]["detail"]

    cambio = client.post(
        "/api/v1/auth/password",
        json={"current_password": ADMIN_PASSWORD, "new_password": "Nueva-Clave-Segura-1"},
    )
    assert cambio.status_code == 204
    assert client.get("/api/v1/users").status_code == 200
    # El cambio cierra el resto de sesiones del usuario
    assert otro.get("/api/v1/auth/me").status_code == 401
    with Session(migrated_engine) as db:
        assert db.query(User).filter_by(username="admin").one().must_change_password is False


def test_cambio_de_contrasena_exige_la_actual(
    client: TestClient, add_user: Callable[..., int]
) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)

    response = client.post(
        "/api/v1/auth/password",
        json={"current_password": "equivocada", "new_password": "Otra-Clave-Valida-1"},
    )

    assert response.status_code == 401


def test_administrador_inicial_con_password_no_valida_falla_claramente(
    settings: Settings, migrated_engine: Engine, clean_users: None
) -> None:
    settings.auth.initial_admin_password = pydantic.SecretStr("admin")

    with pytest.raises(PasswordPolicyError):
        ensure_initial_admin(session_factory(migrated_engine), settings.auth)
