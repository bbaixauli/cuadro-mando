"""Login con LDAP de extremo a extremo (API + BBDD interna + OpenLDAP con TLS)."""

from __future__ import annotations

import socket
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cuadro_mando.config import Settings
from cuadro_mando.main import create_app
from tests.integration.api.conftest import MASTER_KEY, USER_PASSWORD, login
from tests.support.containers import DbParams, LdapParams
from tests.unit.api.conftest import make_settings

AddUser = Callable[..., int]
AddRole = Callable[..., int]


def _ldap_config(ldap: LdapParams, **overrides: object) -> dict[str, object]:
    assert ldap.tls_port is not None
    return {
        "enabled": True,
        "urls": [f"ldaps://{ldap.host}:{ldap.tls_port}"],
        "ca_file": ldap.ca_file,
        "bind_dn": ldap.bind_dn,
        "bind_password": ldap.bind_password,
        "user_search_base": f"ou=usuarios,{ldap.base_dn}",
        "extra_attributes": ["departmentNumber"],
        "group_search_base": f"ou=grupos,{ldap.base_dn}",
        "timeout_seconds": 3,
    } | overrides


@pytest.fixture
def ldap_overrides() -> dict[str, object]:
    return {}


@pytest.fixture
def settings(
    internal_db: DbParams, ldap_server: LdapParams, ldap_overrides: dict[str, object]
) -> Settings:
    return make_settings(
        database={"url": internal_db.sqlalchemy_url},
        auth={"max_failed_logins": 3, "lockout_minutes": 15},
        secrets={"master_key": MASTER_KEY},
        ldap=_ldap_config(ldap_server, **ldap_overrides),
    )


def _login(client: TestClient, username: str, password: str) -> int:
    return client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    ).status_code


def test_primer_acceso_crea_el_usuario_con_atributos_y_roles(
    client: TestClient, add_role: AddRole
) -> None:
    add_role("Dirección", ["audit.view"], ldap_groups=["direccion"])  # grupo anidado
    add_role(
        "Analistas", ["queries.create"], ldap_groups=["cn=analistas,ou=grupos,dc=example,dc=org"]
    )
    add_role("Compras", [], ldap_groups=["compras"])

    body = login(client, "Ana", "ana-pass")

    user = body["user"]
    assert isinstance(user, dict)
    assert user["username"] == "ana"
    assert user["auth_source"] == "ldap"
    assert user["display_name"] == "Ana García"
    assert user["email"] == "ana@example.org"
    assert [r["name"] for r in user["roles"]] == ["Analistas", "Dirección"]
    assert body["permissions"] == ["audit.view", "queries.create"]
    assert client.get("/api/v1/info").json()["ldap_enabled"] is True


def test_los_roles_mapeados_se_sincronizan_en_cada_acceso(
    client: TestClient, new_client: Callable[[], TestClient], add_user: AddUser, add_role: AddRole
) -> None:
    analistas = add_role("Analistas", ldap_groups=["analistas"])
    manual = add_role("Manual")
    login(client, "luis", "luis-pass")
    admin = new_client()
    add_user("jefa", is_superuser=True)
    login(admin, "jefa", USER_PASSWORD)
    luis = admin.get("/api/v1/users", params={"q": "luis"}).json()["items"][0]
    admin.patch(f"/api/v1/users/{luis['id']}", json={"role_ids": [analistas, manual]})
    admin.patch(f"/api/v1/roles/{analistas}", json={"ldap_groups": ["otro-grupo"]})

    body = login(new_client(), "luis", "luis-pass")

    user = body["user"]
    assert isinstance(user, dict)
    assert [r["name"] for r in user["roles"]] == ["Manual"]  # el manual se conserva


def test_credenciales_incorrectas_y_bloqueo(client: TestClient) -> None:
    login(client, "marta", "marta-pass")  # crea el usuario

    codes = [_login(client, "marta", "mala") for _ in range(3)]

    assert codes == [401, 401, 401]
    respuesta = client.post(
        "/api/v1/auth/login", json={"username": "marta", "password": "marta-pass"}
    )
    assert respuesta.json()["error"]["code"] == "account_locked"


def test_usuario_local_tiene_prioridad(client: TestClient, add_user: AddUser) -> None:
    add_user("pedro", "Clave-Local-Segura-2026")

    assert _login(client, "pedro", "pedro-ldap-pass") == 401
    assert _login(client, "pedro", "Clave-Local-Segura-2026") == 200


def test_desconocido_y_contrasena_vacia(client: TestClient) -> None:
    assert _login(client, "nadie", "x") == 401
    respuesta = client.post("/api/v1/auth/login", json={"username": "ana", "password": ""})
    assert respuesta.status_code in {401, 422}


def test_usuario_ldap_desactivado(
    client: TestClient, new_client: Callable[[], TestClient], add_user: AddUser
) -> None:
    login(client, "ana", "ana-pass")
    admin = new_client()
    add_user("jefa", is_superuser=True)
    login(admin, "jefa", USER_PASSWORD)
    ana = admin.get("/api/v1/users", params={"q": "ana"}).json()["items"][0]
    admin.patch(f"/api/v1/users/{ana['id']}", json={"is_active": False})

    assert _login(new_client(), "ana", "ana-pass") == 401


@pytest.mark.parametrize("ldap_overrides", [{"required_group": "administradores"}])
def test_grupo_requerido(client: TestClient) -> None:
    assert _login(client, "ana", "ana-pass") == 200
    assert _login(client, "luis", "luis-pass") == 401


@pytest.mark.parametrize("ldap_overrides", [{"auto_create_users": False}])
def test_sin_alta_automatica(client: TestClient, migrated_engine: object) -> None:
    assert _login(client, "ana", "ana-pass") == 401


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def down_app(settings: Settings, clean_users: None) -> FastAPI:
    ldap = settings.ldap.model_copy(update={"urls": [f"ldaps://127.0.0.1:{_free_port()}"]})
    return create_app(settings.model_copy(update={"ldap": ldap}))


def test_ldap_caido(down_app: FastAPI, add_user: AddUser) -> None:
    add_user("local")
    with TestClient(down_app) as client:
        respuesta = client.post(
            "/api/v1/auth/login", json={"username": "ana", "password": "ana-pass"}
        )

        assert respuesta.status_code == 503
        assert respuesta.json()["error"]["code"] == "ldap_unavailable"
        assert _login(client, "local", USER_PASSWORD) == 200  # los locales siguen entrando


def test_grupos_ldap_en_roles(client: TestClient, add_user: AddUser) -> None:
    add_user("jefa", is_superuser=True)
    login(client, "jefa", USER_PASSWORD)

    creado = client.post(
        "/api/v1/roles", json={"name": "Ventas", "ldap_groups": [" ventas ", "cn=x,dc=y"]}
    ).json()
    modificado = client.patch(f"/api/v1/roles/{creado['id']}", json={"ldap_groups": []}).json()

    assert creado["ldap_groups"] == ["cn=x,dc=y", "ventas"]
    assert modificado["ldap_groups"] == []


# --- Diagnóstico (POST /ldap/test) ------------------------------------------------------------


def test_probar_ldap_con_usuario_muestra_grupos_y_roles(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    add_role("Dirección", ["audit.view"], ldap_groups=["direccion"])
    add_role("Compras", [], ldap_groups=["compras"])
    add_user("jefa", is_superuser=True)
    login(client, "jefa", USER_PASSWORD)

    respuesta = client.post("/api/v1/ldap/test", json={"username": "Ana", "password": "ana-pass"})

    assert respuesta.status_code == 200, respuesta.text
    resultado = respuesta.json()
    assert resultado["ok"] is True
    pasos = {p["key"]: p["status"] for p in resultado["steps"]}
    assert pasos["password"] == "ok"
    assert pasos["roles"] == "ok"
    usuario = resultado["user"]
    assert usuario["dn"] == "uid=ana,ou=usuarios,dc=example,dc=org"
    assert "direccion" in usuario["groups"]
    assert usuario["roles"] == ["Dirección"]
    assert usuario["exists"] is False
    assert usuario["attributes"] == {"departmentNumber": ["VENTAS"]}

    auditoria = client.get("/api/v1/audit/events", params={"action": "ldap.test"}).json()["items"][
        0
    ]
    assert auditoria["detail"] == {"username": "ana"}
    assert "ana-pass" not in str(auditoria)


def test_probar_ldap_con_contrasena_incorrecta(client: TestClient, add_user: AddUser) -> None:
    add_user("jefa", is_superuser=True)
    login(client, "jefa", USER_PASSWORD)

    resultado = client.post(
        "/api/v1/ldap/test", json={"username": "ana", "password": "mala"}
    ).json()

    assert resultado["ok"] is False
    fallo = next(p for p in resultado["steps"] if p["status"] == "failed")
    assert fallo["key"] == "password"
    assert fallo["code"] == "LDAP-49"
    assert resultado["user"] is None


def test_probar_ldap_requiere_permiso(client: TestClient, add_user: AddUser) -> None:
    add_user("lector")
    login(client, "lector", USER_PASSWORD)

    assert client.post("/api/v1/ldap/test", json={}).status_code == 403


def test_probar_ldap_con_valores_sin_guardar(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    add_role("Sistemas", ["settings.manage"], users=[add_user("sistemas")])
    add_role("Analistas", [], ldap_groups=["analistas"])
    login(client, "sistemas", USER_PASSWORD)

    body = {"username": "luis", "password": "luis-pass"}
    vigente = client.post("/api/v1/settings/ldap/test", json=body).json()
    borrador = client.post(
        "/api/v1/settings/ldap/test",
        json=body | {"values": {"required_group": "administradores"}},
    ).json()

    assert vigente["ok"] is True
    assert vigente["user"]["roles"] == ["Analistas"]
    pasos = {p["key"]: p["status"] for p in vigente["steps"]}
    assert pasos["known_groups"] == "ok"  # el grupo del rol existe
    assert borrador["ok"] is False
    fallo = next(p for p in borrador["steps"] if p["status"] == "failed")
    assert fallo["key"] == "required_group"
    # No se ha guardado nada.
    grupos = client.get("/api/v1/settings").json()
    assert next(g for g in grupos if g["group"] == "ldap")["stored"] is False


def test_cambiar_ldap_desde_la_administracion_reconfigura_el_login(
    client: TestClient, new_client: Callable[[], TestClient], add_user: AddUser
) -> None:
    add_user("jefa", is_superuser=True)
    login(client, "jefa", USER_PASSWORD)
    assert _login(new_client(), "luis", "luis-pass") == 200

    respuesta = client.put(
        "/api/v1/settings/ldap", json={"values": {"required_group": "administradores"}}
    )

    assert respuesta.status_code == 200, respuesta.text
    assert _login(new_client(), "luis", "luis-pass") != 200
    assert _login(new_client(), "ana", "ana-pass") == 200


def test_un_usuario_de_ldap_no_puede_dejarse_fuera(client: TestClient, add_role: AddRole) -> None:
    add_role("Sistemas", ["settings.manage"], ldap_groups=["analistas"])
    login(client, "luis", "luis-pass")

    def guardar(values: dict[str, object], **extra: object) -> dict[str, object]:
        respuesta = client.put("/api/v1/settings/ldap", json={"values": values, **extra})
        body: dict[str, object] = respuesta.json()
        return body

    desactivar = guardar({"enabled": False})
    grupo = guardar({"required_group": "administradores"})

    error: dict[str, object] = desactivar["error"]  # type: ignore[assignment]
    assert (error["code"], error["detail"]) == ("would_lock_out", {"reason": "disabled"})
    assert grupo["error"]["detail"] == {"reason": "required_group"}  # type: ignore[index]
    assert guardar({"required_group": "analistas"})["group"] == "ldap"
    forzado = guardar({"required_group": "administradores"}, force=True)
    assert forzado["group"] == "ldap"
