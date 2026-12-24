"""Configuración desde la administración (#98): API, copia inicial, auditoría y propagación."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from cuadro_mando import runtime_settings as rs
from cuadro_mando.config import LlmSettings, SecretsSettings, Settings
from cuadro_mando.crypto import SecretBox, generate_key
from cuadro_mando.db.models import AppConfig, AuditEvent
from cuadro_mando.diagnostics.system import SystemDeps
from cuadro_mando.diagnostics.system import _settings as _settings_section
from tests.integration.api.conftest import MASTER_KEY, USER_PASSWORD, login
from tests.support.fake_llm import FakeLlm, fake_llm

pytestmark = pytest.mark.integration

AddUser = Callable[..., int]
AddRole = Callable[..., int]


@pytest.fixture
def admin(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    add_role("Sistemas", ["settings.manage"], users=[add_user("sistemas")])
    login(client, "sistemas", USER_PASSWORD)
    return client


def _group(client: TestClient, name: str) -> dict[str, Any]:
    groups: list[dict[str, Any]] = client.get("/api/v1/settings").json()
    return next(g for g in groups if g["group"] == name)


def _field(group: dict[str, Any], name: str) -> dict[str, Any]:
    fields: list[dict[str, Any]] = group["fields"]
    return next(f for f in fields if f["name"] == name)


def test_solo_quien_tiene_el_permiso_la_ve_y_la_cambia(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    assert client.get("/api/v1/settings").status_code == 401
    add_role("Diseño", ["appearance.manage", "connections.manage"], users=[add_user("diseno")])
    login(client, "diseno", USER_PASSWORD)

    assert client.get("/api/v1/settings").status_code == 403
    assert client.put("/api/v1/settings/auth", json={"values": {}}).status_code == 403
    assert client.delete("/api/v1/settings/auth").status_code == 403


def test_lista_cada_grupo_con_su_origen_y_sus_limites(admin: TestClient) -> None:
    auth = _group(admin, "auth")

    assert auth["title"] == "Autenticación y sesiones"
    assert auth["stored"] is False
    intentos = _field(auth, "max_failed_logins")
    # Sin copiar aún a la BBDD, el valor del entorno (lo fija la prueba).
    assert intentos | {"spec": None} == {
        "name": "max_failed_logins",
        "env_var": "CM_AUTH__MAX_FAILED_LOGINS",
        "description": "Intentos fallidos antes de bloquear.",
        "value": 3,
        "default": 5,
        "source": "env",
        "env_ignored": False,
        "secret": False,
        "is_set": None,
        "spec": None,
    }
    clases = _field(auth, "password_min_classes")["spec"]
    assert clases | {} == {
        "kind": "integer",
        "minimum": 0,
        "maximum": 4,
        "exclusive_minimum": None,
        "options": None,
        "nullable": False,
        "multiline": False,
    }
    assert _field(_group(admin, "audit"), "api_calls")["spec"]["kind"] == "boolean"
    assert {g["group"] for g in admin.get("/api/v1/settings").json()} == set(rs.EDITABLE)


def test_el_cambio_se_aplica_al_momento_y_queda_en_la_auditoria(
    admin: TestClient, new_client: Callable[[], TestClient], add_user: AddUser, engine: Engine
) -> None:
    add_user("ana")

    response = admin.put("/api/v1/settings/auth", json={"values": {"max_failed_logins": 1}})

    assert response.status_code == 200
    intentos = _field(response.json(), "max_failed_logins")
    assert (intentos["value"], intentos["source"]) == (1, "admin")
    # El resto del grupo se copió del entorno al guardar por primera vez.
    assert _field(response.json(), "lockout_minutes")["source"] == "admin"
    # Con un solo intento, el primer fallo ya bloquea (con los 3 del entorno no lo haría).
    anonimo = new_client()
    first = anonimo.post("/api/v1/auth/login", json={"username": "ana", "password": "mala"})
    second = anonimo.post("/api/v1/auth/login", json={"username": "ana", "password": USER_PASSWORD})
    assert first.json()["error"]["code"] == "account_locked"
    assert second.json()["error"]["code"] == "account_locked"

    with Session(engine) as db:
        event = db.scalars(select(AuditEvent).where(AuditEvent.action == "settings.update")).one()
    assert event.username == "sistemas"
    assert event.detail == {
        "group": "auth",
        "changes": [{"field": "max_failed_logins", "before": 3, "after": 1}],
    }


def test_rechaza_valores_no_validos_sin_guardar_nada(admin: TestClient) -> None:
    response = admin.put(
        "/api/v1/settings/audit",
        json={"values": {"purge_cron": "cada noche", "retention_days": -1}},
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_settings"
    assert {p["field"] for p in error["detail"]} == {"retention_days"}
    response = admin.put("/api/v1/settings/audit", json={"values": {"purge_cron": "cada noche"}})
    assert {p["field"] for p in response.json()["error"]["detail"]} == {"purge_cron"}
    unknown = admin.put("/api/v1/settings/auth", json={"values": {"cookie_secure": False}})
    assert unknown.status_code == 422
    assert unknown.json()["error"]["detail"][0]["field"] == "cookie_secure"
    assert _group(admin, "audit")["stored"] is False


def test_restablecer_vuelve_al_valor_por_defecto_y_avisa_del_entorno(admin: TestClient) -> None:
    admin.put("/api/v1/settings/auth", json={"values": {"lockout_minutes": 60}})
    one = admin.put("/api/v1/settings/auth", json={"reset": ["lockout_minutes"]}).json()
    assert (_field(one, "lockout_minutes")["value"], _field(one, "lockout_minutes")["source"]) == (
        15,
        "default",
    )

    response = admin.delete("/api/v1/settings/auth")

    assert response.status_code == 200
    intentos = _field(response.json(), "max_failed_logins")
    # El entorno dice 3, pero manda la administración (valor por defecto).
    assert (intentos["value"], intentos["source"], intentos["env_ignored"]) == (5, "default", True)


def test_la_copia_inicial_es_solo_la_primera_vez(
    migrated_engine: Engine, settings: Settings, clean_users: None
) -> None:
    with Session(migrated_engine) as db, db.begin():
        copied = rs.seed(db, settings).copied
    assert copied["auth"] == ["CM_AUTH__MAX_FAILED_LOGINS", "CM_AUTH__LOCKOUT_MINUTES"]
    assert "worker" not in copied  # sin variables: no se crea la fila, sigue el entorno
    with Session(migrated_engine) as db, db.begin():
        assert rs.load(db)["auth"] == {"max_failed_logins": 3, "lockout_minutes": 15}
        rs.update(db, settings, "auth", {"max_failed_logins": 9})

    changed = settings.model_copy(
        update={"auth": settings.auth.model_copy(update={"max_failed_logins": 4})}
    )
    with Session(migrated_engine) as db, db.begin():
        assert rs.seed(db, changed).copied == {}
        assert rs.load(db)["auth"]["max_failed_logins"] == 9


def test_los_demas_procesos_lo_aplican_sin_reiniciar(
    admin: TestClient, migrated_engine: Engine, settings: Settings
) -> None:
    # Otro proceso (otro worker de la API, el worker o el planificador) con su propia caché.
    other = rs.SettingsProvider(settings, sessionmaker(migrated_engine), ttl=0)
    assert other.current().datasets.export_ttl_hours == 24

    admin.put("/api/v1/settings/datasets", json={"values": {"export_ttl_hours": 48}})

    assert other.current().datasets.export_ttl_hours == 48
    assert other.current().worker.threads == settings.worker.threads


def test_el_estado_del_sistema_avisa_de_las_variables_que_ya_no_mandan(
    admin: TestClient, migrated_engine: Engine, settings: Settings
) -> None:
    deps = SystemDeps(settings, migrated_engine, redis=None, env=settings)  # type: ignore[arg-type]
    before = _settings_section(deps).steps[0]
    assert before.status == "ok"
    assert "Sin copiar aún del entorno: auth" in before.message

    admin.put("/api/v1/settings/auth", json={"values": {"max_failed_logins": 6}})

    after = _settings_section(deps).steps[0]
    assert after.status == "warning"
    assert "CM_AUTH__MAX_FAILED_LOGINS" in f"{after.message} {after.hint}"


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def _sin_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)


def test_los_secretos_se_guardan_cifrados_y_no_se_devuelven(
    admin: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    valores = {"enabled": True, "base_url": llm.url, "model": "general", "api_key": "sk-nueva"}

    respuesta = admin.put("/api/v1/settings/llm", json={"values": valores})

    assert respuesta.status_code == 200, respuesta.text
    assert "sk-nueva" not in respuesta.text
    clave = _field(respuesta.json(), "api_key")
    assert (clave["value"], clave["secret"], clave["is_set"]) == (None, True, True)
    assert clave["spec"]["kind"] == "secret"
    assert _field(respuesta.json(), "ca_pem")["spec"]["multiline"] is True
    with Session(migrated_engine) as db:
        fila = rs.load(db)["llm"]
        assert fila["api_key"] != "sk-nueva"
        state = admin.app.state  # type: ignore[attr-defined]
        clave_vigente = rs.effective(state.settings, rs.load(db), state.secret_box).llm.api_key
        assert clave_vigente is not None
        assert clave_vigente.get_secret_value() == "sk-nueva"
        evento = db.scalars(select(AuditEvent).where(AuditEvent.action == "settings.update")).one()
    assert evento.detail is not None
    assert {"field": "api_key", "before": False, "after": True} in evento.detail["changes"]

    # Sin volver a enviarla, se conserva; con null, se borra.
    otra = admin.put("/api/v1/settings/llm", json={"values": {"model": "sql-coder"}})
    assert _field(otra.json(), "api_key")["is_set"] is True
    borrada = admin.put("/api/v1/settings/llm", json={"values": {"api_key": None}})
    assert _field(borrada.json(), "api_key")["is_set"] is False


@pytest.mark.usefixtures("_sin_proxy")
def test_modelos_y_prueba_del_llm_con_valores_sin_guardar(admin: TestClient, llm: FakeLlm) -> None:
    llm.model_info = [{"model_name": "general", "model_info": {"max_input_tokens": 128000}}]
    valores = {"base_url": llm.url, "api_key": "sk-borrador"}

    modelos = admin.post("/api/v1/settings/llm/models", json={"values": valores}).json()
    prueba = admin.post(
        "/api/v1/settings/llm/test", json={"values": valores | {"model": "general"}}
    ).json()

    assert modelos["error"] is None
    assert modelos["models"][0] == {
        "id": "general",
        "max_input_tokens": 128000,
        "max_output_tokens": None,
    }
    assert [m["id"] for m in modelos["models"]] == ["general", "modelo-de-pruebas", "sql-coder"]
    assert llm.requests[0].headers["Authorization"] == "Bearer sk-borrador"
    assert prueba["ok"] is True, prueba
    assert prueba["reply"] == "OK"
    assert _group(admin, "llm")["stored"] is False


def test_modelos_sin_url_y_borrador_no_valido(admin: TestClient) -> None:
    sin_url = admin.post("/api/v1/settings/llm/models", json={}).json()
    no_valido = admin.post(
        "/api/v1/settings/llm/models", json={"values": {"ca_pem": "no es un certificado"}}
    )

    assert sin_url == {"models": [], "error": "Falta la URL del servidor.", "hint": None}
    assert no_valido.status_code == 422
    assert no_valido.json()["error"]["detail"][0]["field"] == "ca_pem"


def test_copia_inicial_y_rotacion_de_los_secretos(
    migrated_engine: Engine, settings: Settings, clean_users: None
) -> None:
    env = settings.model_copy(
        update={"llm": LlmSettings(base_url="http://llm", api_key=SecretStr("sk-entorno"))}
    )
    old = SecretBox.from_settings(SecretsSettings.model_validate({"master_key": MASTER_KEY}))

    # Sin clave maestra, el grupo con secretos no se copia (se perderían) y sigue el entorno.
    with Session(migrated_engine) as db, db.begin():
        result = rs.seed(db, env, None)
    assert result.skipped == {"llm": ["CM_LLM__API_KEY"]}
    assert "llm" not in result.copied
    with Session(migrated_engine) as db, db.begin():
        db.execute(delete(AppConfig).where(AppConfig.name.like("settings.%")))

    with Session(migrated_engine) as db, db.begin():
        result = rs.seed(db, env, old)
    assert "CM_LLM__API_KEY" in result.copied["llm"]
    with Session(migrated_engine) as db:
        token = rs.load(db)["llm"]["api_key"]
        assert token != "sk-entorno"
        assert rs.secret_tokens(db) == [("settings.llm.api_key", token)]

    new = SecretBox.from_settings(
        SecretsSettings.model_validate({"master_key": generate_key(), "previous_keys": MASTER_KEY})
    )
    with Session(migrated_engine) as db, db.begin():
        assert rs.rotate(db, new) == 1
    with Session(migrated_engine) as db, db.begin():
        assert rs.rotate(db, new) == 0
        llm = rs.effective(env, rs.load(db), new).llm
    assert llm.api_key is not None
    assert llm.api_key.get_secret_value() == "sk-entorno"
