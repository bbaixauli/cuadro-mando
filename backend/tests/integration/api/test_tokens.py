from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Callable, Iterator
from typing import Annotated

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from cuadro_mando.auth.deps import require_scope
from cuadro_mando.auth.permissions import Principal
from cuadro_mando.auth.tokens import TokenScope
from cuadro_mando.db.models import ApiToken
from cuadro_mando.db.types import utcnow
from tests.integration.api.conftest import USER_PASSWORD, login

AddUser = Callable[..., int]
AddRole = Callable[..., int]


@pytest.fixture
def scoped_app(app: FastAPI) -> FastAPI:
    """Endpoints de prueba que aceptan tokens (los de datos llegarán con las descargas y cargas)."""
    router = APIRouter(prefix="/api/test")

    @router.get("/lectura")
    def lectura(p: Annotated[Principal, require_scope(TokenScope.READ)]) -> dict[str, str]:
        return {"user": p.username}

    @router.post("/carga")
    def carga(p: Annotated[Principal, require_scope(TokenScope.UPLOAD)]) -> dict[str, str]:
        return {"user": p.username}

    app.include_router(router)
    return app


@pytest.fixture
def api(scoped_app: FastAPI) -> Iterator[TestClient]:
    """Cliente sin cookies, como una integración."""
    with TestClient(scoped_app) as c:
        yield c


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create(client: TestClient, **body: object) -> dict[str, object]:
    respuesta = client.post(
        "/api/v1/tokens", json={"name": "Integración", "scopes": ["read"]} | body
    )
    assert respuesta.status_code == 201, respuesta.text
    created: dict[str, object] = respuesta.json()
    return created


def test_token_personal_se_muestra_una_vez_y_se_guarda_como_hash(
    client: TestClient, add_user: AddUser, migrated_engine: Engine
) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)

    creado = _create(client, expires_in_days=30)
    lista = client.get("/api/v1/tokens").json()

    valor = str(creado["token"])
    assert valor.startswith(f"{creado['prefix']}_")
    assert creado["status"] == "active"
    assert "token" not in lista[0]
    assert lista[0]["prefix"] == creado["prefix"]
    with Session(migrated_engine) as db:
        guardado = db.get_one(ApiToken, creado["id"])
        assert guardado.token_hash == hashlib.sha256(valor.encode()).hexdigest()
        assert valor not in {guardado.token_hash, guardado.prefix}
        assert (guardado.expires_at - guardado.created_at).days == 30


def test_acceso_con_token_valido_registra_el_uso(
    client: TestClient, api: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    ana = add_user("ana")
    add_role("Auditores", ["audit.view"], users=[ana])
    login(client, "ana", USER_PASSWORD)
    valor = str(_create(client)["token"])

    whoami = api.get("/api/v1/auth/whoami", headers=_bearer(valor))
    lectura = api.get("/api/test/lectura", headers=_bearer(valor))

    assert whoami.status_code == 200
    assert whoami.json()["user"]["username"] == "ana"
    assert whoami.json()["scopes"] == ["read"]
    assert whoami.json()["permissions"] == ["audit.view"]
    assert lectura.json() == {"user": "ana"}
    token = client.get("/api/v1/tokens").json()[0]
    assert token["last_used_at"] is not None
    assert token["last_used_ip"] == "testclient"


def test_ambitos(client: TestClient, api: TestClient, add_user: AddUser) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)
    lectura = str(_create(client, scopes=["read"])["token"])
    carga = str(_create(client, scopes=["upload"])["token"])

    sin_ambito = api.post("/api/test/carga", headers=_bearer(lectura))

    assert sin_ambito.status_code == 403
    assert sin_ambito.json()["error"]["code"] == "insufficient_scope"
    # Con token no hace falta CSRF
    assert api.post("/api/test/carga", headers=_bearer(carga)).status_code == 200
    assert api.get("/api/test/lectura", headers=_bearer(carga)).status_code == 403


def test_token_revocado_caducado_o_falso(
    client: TestClient, api: TestClient, add_user: AddUser, migrated_engine: Engine
) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)
    revocado = _create(client)
    caducado = _create(client)
    assert client.delete(f"/api/v1/tokens/{revocado['id']}").status_code == 204
    with Session(migrated_engine) as db, db.begin():
        db.execute(
            update(ApiToken)
            .where(ApiToken.id == caducado["id"])
            .values(expires_at=utcnow() - dt.timedelta(seconds=1))
        )

    for valor in [revocado["token"], caducado["token"], "cm_falso_123", "otro-formato"]:
        respuesta = api.get("/api/test/lectura", headers=_bearer(str(valor)))
        assert respuesta.status_code == 401
        assert respuesta.json()["error"]["code"] == "invalid_token"
    estados = {t["id"]: t["status"] for t in client.get("/api/v1/tokens").json()}
    assert estados == {revocado["id"]: "revoked", caducado["id"]: "expired"}


def test_el_token_no_vale_para_la_administracion(
    client: TestClient, api: TestClient, add_user: AddUser
) -> None:
    add_user("jefa", is_superuser=True)
    login(client, "jefa", USER_PASSWORD)
    valor = str(_create(client, scopes=["read", "upload"])["token"])

    respuesta = api.get("/api/v1/users", headers=_bearer(valor))

    assert respuesta.status_code == 401
    assert respuesta.json()["error"]["code"] == "not_authenticated"


def test_usuario_desactivado_invalida_sus_tokens(
    client: TestClient, api: TestClient, add_user: AddUser, new_client: Callable[[], TestClient]
) -> None:
    ana = add_user("ana")
    login(client, "ana", USER_PASSWORD)
    valor = str(_create(client)["token"])
    admin = new_client()
    add_user("jefa", is_superuser=True)
    login(admin, "jefa", USER_PASSWORD)
    admin.patch(f"/api/v1/users/{ana}", json={"is_active": False})

    assert api.get("/api/test/lectura", headers=_bearer(valor)).status_code == 401


def test_caducidad_limitada_y_validaciones(client: TestClient, add_user: AddUser) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)

    largo = _create(client, expires_in_days=10_000)
    sin_ambitos = client.post("/api/v1/tokens", json={"name": "x", "scopes": []})
    desconocido = client.post("/api/v1/tokens", json={"name": "x", "scopes": ["admin"]})
    sin_nombre = client.post("/api/v1/tokens", json={"name": "  ", "scopes": ["read"]})

    caduca = dt.datetime.fromisoformat(str(largo["expires_at"]))
    creado = dt.datetime.fromisoformat(str(largo["created_at"]))
    assert (caduca - creado).days == 365
    assert sin_ambitos.status_code == desconocido.status_code == sin_nombre.status_code == 422


def test_no_se_revocan_tokens_ajenos(
    client: TestClient, add_user: AddUser, new_client: Callable[[], TestClient]
) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)
    token = _create(client)
    luis = new_client()
    add_user("luis")
    login(luis, "luis", USER_PASSWORD)

    assert luis.delete(f"/api/v1/tokens/{token['id']}").status_code == 404
    assert luis.get("/api/v1/tokens").json() == []


# --- Cuentas de servicio ---


def test_cuenta_de_servicio_con_token(
    client: TestClient, api: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    add_user("jefa", is_superuser=True)
    lectores = add_role("Lectores", ["audit.view"])
    login(client, "jefa", USER_PASSWORD)

    cuenta = client.post(
        "/api/v1/users/service-accounts",
        json={"username": "etl-nocturno", "display_name": "ETL nocturno", "role_ids": [lectores]},
    ).json()
    token = client.post(
        f"/api/v1/users/{cuenta['id']}/tokens",
        json={"name": "Carga diaria", "scopes": ["upload"]},
    ).json()
    whoami = api.get("/api/v1/auth/whoami", headers=_bearer(token["token"])).json()
    lista = client.get(f"/api/v1/users/{cuenta['id']}/tokens").json()
    revocado = client.delete(f"/api/v1/users/{cuenta['id']}/tokens/{token['id']}")

    assert cuenta["auth_source"] == "service"
    assert whoami["user"]["username"] == "etl-nocturno"
    assert whoami["permissions"] == ["audit.view"]
    assert [t["name"] for t in lista] == ["Carga diaria"]
    assert revocado.status_code == 204
    assert api.get("/api/v1/auth/whoami", headers=_bearer(token["token"])).status_code == 401


def test_la_cuenta_de_servicio_no_inicia_sesion(client: TestClient, add_user: AddUser) -> None:
    add_user("jefa", is_superuser=True)
    login(client, "jefa", USER_PASSWORD)
    client.post("/api/v1/users/service-accounts", json={"username": "etl", "display_name": "ETL"})

    for password in ["", "cualquiera"]:
        respuesta = client.post(
            "/api/v1/auth/login", json={"username": "etl", "password": password}
        )
        assert respuesta.status_code in {401, 422}


def test_tokens_solo_para_cuentas_de_servicio(client: TestClient, add_user: AddUser) -> None:
    add_user("jefa", is_superuser=True)
    luis = add_user("luis")
    login(client, "jefa", USER_PASSWORD)

    respuesta = client.post(f"/api/v1/users/{luis}/tokens", json={"name": "x", "scopes": ["read"]})

    assert respuesta.status_code == 409


def test_no_obtiene_tokens_de_una_cuenta_con_mas_permisos(
    client: TestClient,
    new_client: Callable[[], TestClient],
    add_user: AddUser,
    add_role: AddRole,
    migrated_engine: Engine,
) -> None:
    ana = add_user("ana")
    add_role("Gestores", ["users.manage"], users=[ana])
    jefa = new_client()
    add_user("jefa", is_superuser=True)
    login(jefa, "jefa", USER_PASSWORD)
    admins = add_role("Admins de roles", ["roles.manage"])
    cuenta = jefa.post(
        "/api/v1/users/service-accounts",
        json={"username": "robot", "display_name": "Robot", "role_ids": [admins]},
    ).json()
    login(client, "ana", USER_PASSWORD)

    respuesta = client.post(
        f"/api/v1/users/{cuenta['id']}/tokens", json={"name": "x", "scopes": ["read"]}
    )

    assert respuesta.status_code == 403
    assert respuesta.json()["error"]["code"] == "permission_escalation"
    with Session(migrated_engine) as db:
        assert db.scalars(select(ApiToken)).all() == []
