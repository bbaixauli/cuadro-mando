"""Configuración desde la administración (#98): API, copia inicial, auditoría y propagación."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from cuadro_mando import runtime_settings as rs
from cuadro_mando.config import Settings
from cuadro_mando.db.models import AuditEvent
from cuadro_mando.diagnostics.system import SystemDeps
from cuadro_mando.diagnostics.system import _settings as _settings_section
from tests.integration.api.conftest import USER_PASSWORD, login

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
        copied = rs.seed(db, settings)
    assert copied["auth"] == ["CM_AUTH__MAX_FAILED_LOGINS", "CM_AUTH__LOCKOUT_MINUTES"]
    assert copied["worker"] == []
    with Session(migrated_engine) as db, db.begin():
        assert rs.load(db)["auth"] == {"max_failed_logins": 3, "lockout_minutes": 15}
        rs.update(db, settings, "auth", {"max_failed_logins": 9})

    changed = settings.model_copy(
        update={"auth": settings.auth.model_copy(update={"max_failed_logins": 4})}
    )
    with Session(migrated_engine) as db, db.begin():
        assert rs.seed(db, changed) == {}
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
