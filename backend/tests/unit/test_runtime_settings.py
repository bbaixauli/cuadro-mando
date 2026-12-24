"""Configuración editable desde la administración (#98): combinación, validación y caché."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy.orm import Session

from cuadro_mando import runtime_settings as rs
from cuadro_mando.config import LlmSettings, SecretsSettings, Settings, check_pem, tls_context
from cuadro_mando.crypto import SecretBox, generate_key
from cuadro_mando.diagnostics.config import Level, config_issues
from cuadro_mando.jobs.scheduler import Scheduler
from cuadro_mando.jobs.tasks import Jobs
from tests.support.tls import create_server_cert
from tests.unit.api.conftest import make_settings


def _env() -> Settings:
    return make_settings(
        auth={"max_failed_logins": 3},
        worker={"timezone": "Atlantic/Canary", "threads": 8},
    )


def test_sin_fila_manda_el_entorno() -> None:
    env = _env()

    assert rs.effective(env, {}) is env
    assert rs.source(env, {}, "auth", "max_failed_logins") == "env"
    assert rs.source(env, {}, "auth", "lockout_minutes") == "default"


def test_con_fila_manda_la_administracion_y_lo_demas_vuelve_al_valor_por_defecto() -> None:
    env = _env()
    stored = {"auth": {"lockout_minutes": 30}, "worker": {}}

    settings = rs.effective(env, stored)

    assert settings.auth.lockout_minutes == 30
    # La variable del entorno ya no manda: el campo vuelve a su valor por defecto…
    assert settings.auth.max_failed_logins == 5
    assert settings.worker.timezone == "Europe/Madrid"
    # …pero lo que no es editable sigue saliendo del entorno.
    assert settings.worker.threads == 8
    assert rs.source(env, stored, "auth", "lockout_minutes") == "admin"
    assert rs.source(env, stored, "auth", "max_failed_logins") == "default"
    ignored = {i.variable for i in rs.ignored_env(env, stored)}
    assert ignored == {"CM_AUTH__MAX_FAILED_LOGINS", "CM_WORKER__TIMEZONE"}


def test_un_grupo_guardado_no_valido_se_queda_como_en_el_entorno() -> None:
    env = _env()

    settings = rs.effective(env, {"audit": {"purge_cron": "no es un cron"}})

    assert settings.audit.purge_cron == env.audit.purge_cron


@pytest.mark.parametrize(
    ("group", "row", "field"),
    [
        ("worker", {"timezone": "Marte/Olimpo"}, "timezone"),
        ("worker", {"min_backoff_seconds": 100, "max_backoff_seconds": 10}, "min_backoff_seconds"),
        ("audit", {"dataset_cron": "*/15 * *"}, "dataset_cron"),
        ("connections", {"preview_rows": 500, "preview_max_rows": 100}, "preview_rows"),
        ("auth", {"password_min_classes": 7}, "password_min_classes"),
        ("tables", {"max_rows": "muchas"}, "max_rows"),
    ],
)
def test_valida_el_grupo_completo(group: str, row: dict[str, Any], field: str) -> None:
    with pytest.raises(rs.InvalidSettingsError) as info:
        rs.build_group(_env(), group, row)

    assert field in {p["field"] for p in info.value.problems}


def test_avisa_de_las_variables_que_se_ignoran() -> None:
    env = _env()
    stored: rs.Stored = {"auth": {}}

    issues = [
        i
        for i in config_issues(rs.effective(env, stored), env=env, stored=stored)
        if i.area == "settings"
    ]

    assert [i.level for i in issues] == [Level.WARNING]
    assert "CM_AUTH__MAX_FAILED_LOGINS" in issues[0].message
    # Con el mismo valor en la administración no hay nada que avisar.
    same = config_issues(env, env=env, stored={"auth": {"max_failed_logins": 3}})
    assert [i for i in same if i.area == "settings"] == []


class _FakeDb:
    def __init__(self) -> None:
        self.stored: rs.Stored = {}
        self.reads = 0
        self.fail = False

    @contextlib.contextmanager
    def session(self) -> Iterator[Session]:
        if self.fail:
            raise ConnectionError("BBDD caída")
        self.reads += 1
        yield cast("Session", self)


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> _FakeDb:
    db = _FakeDb()
    monkeypatch.setattr(rs, "load", lambda session: dict(cast("_FakeDb", session).stored))
    return db


def test_el_proveedor_guarda_en_cache_y_avisa_de_los_cambios(fake_db: _FakeDb) -> None:
    now = [0.0]
    provider = rs.SettingsProvider(_env(), fake_db.session, ttl=10, clock=lambda: now[0])
    seen: list[int] = []
    provider.on_change(lambda s: seen.append(s.auth.lockout_minutes))

    assert provider.current().auth.max_failed_logins == 3
    fake_db.stored = {"auth": {"lockout_minutes": 45}}
    now[0] = 5
    assert provider.current().auth.lockout_minutes == 15  # aún en caché
    assert fake_db.reads == 1

    now[0] = 11
    assert provider.current().auth.lockout_minutes == 45
    provider.invalidate()
    provider.current()
    assert fake_db.reads == 3
    assert seen == [15, 45]  # sin cambios en la tercera lectura no se avisa


def test_si_la_bbdd_falla_sigue_con_lo_ultimo_que_leyo(fake_db: _FakeDb) -> None:
    provider = rs.SettingsProvider(_env(), fake_db.session, ttl=0)
    fake_db.stored = {"auth": {"lockout_minutes": 45}}
    assert provider.current().auth.lockout_minutes == 45

    fake_db.fail = True

    assert provider.current().auth.lockout_minutes == 45


def test_sin_bbdd_el_proveedor_devuelve_el_entorno() -> None:
    env = _env()

    assert rs.SettingsProvider(env).current() is env


class _FakeJobs:
    def __init__(self, provider: rs.SettingsProvider) -> None:
        self.provider = provider

    @property
    def settings(self) -> Settings:
        return self.provider.current()


def test_el_planificador_vuelve_a_planificar_la_purga_al_cambiar_la_configuracion(
    fake_db: _FakeDb,
) -> None:
    provider = rs.SettingsProvider(_env(), fake_db.session, ttl=0)
    scheduler = Scheduler(cast("Jobs", _FakeJobs(provider)))
    scheduler.start()
    try:
        assert scheduler._scheduler is not None
        purge = scheduler._scheduler.get_job("purga-auditoria")
        assert purge is not None
        assert "hour='3'" in str(purge.trigger)

        fake_db.stored = {"audit": {"purge_cron": "0 5 * * *"}}
        scheduler.plan_system_jobs()
        purge = scheduler._scheduler.get_job("purga-auditoria")
        assert purge is not None
        assert "hour='5'" in str(purge.trigger)

        fake_db.stored = {"audit": {"retention_days": 0}}
        scheduler.plan_system_jobs()
        assert scheduler._scheduler.get_job("purga-auditoria") is None
        assert scheduler._scheduler.get_job("dataset-uso") is not None
    finally:
        assert scheduler._scheduler is not None
        scheduler._scheduler.shutdown(wait=False)


# --- Secretos (#98, LDAP y LLM) ---------------------------------------------------------


def _box(key: str | None = None) -> SecretBox:
    return SecretBox.from_settings(
        SecretsSettings.model_validate({"master_key": key or generate_key()})
    )


def _ca_pem(tmp_path: Path) -> str:
    return create_server_cert(tmp_path, ["localhost"]).ca_file.read_text(encoding="utf-8")


def test_los_secretos_de_la_fila_van_cifrados_y_no_se_muestran() -> None:
    env = make_settings(llm={"base_url": "http://llm", "api_key": "sk-entorno"})
    box = _box()
    token = box.encrypt("sk-fila", rs.purpose("llm", "api_key"))

    llm = rs.build_group(env, "llm", {"api_key": token, "base_url": "http://otro"}, box)

    assert isinstance(llm, LlmSettings)
    assert llm.api_key is not None
    assert llm.api_key.get_secret_value() == "sk-fila"
    shown = rs.public_values(llm, "llm", rs.EDITABLE["llm"])
    assert shown["api_key"] is True
    assert "sk-fila" not in str(shown)
    # Con la clave de otro propósito no se descifra: el grupo se queda como en el entorno.
    wrong = box.encrypt("sk-fila", rs.purpose("ldap", "bind_password"))
    settings = rs.effective(env, {"llm": {"api_key": wrong}}, box)
    assert settings.llm.base_url == "http://llm"
    assert rs.is_secret("ldap", "bind_password")
    assert not rs.is_secret("ldap", "bind_dn")


def test_sin_clave_maestra_no_se_leen_los_secretos_guardados() -> None:
    env = make_settings()
    token = _box().encrypt("sk", rs.purpose("llm", "api_key"))

    with pytest.raises(rs.InvalidSettingsError):
        rs.build_group(env, "llm", {"api_key": token})


def test_la_ca_en_pem_se_valida(tmp_path: Path) -> None:
    pem = _ca_pem(tmp_path)

    assert check_pem(f"  {pem}  ") == pem.strip() + "\n"
    assert check_pem("") is None
    with pytest.raises(ValueError, match="PEM"):
        check_pem("no es un certificado")
    with pytest.raises(rs.InvalidSettingsError) as exc:
        rs.build_group(make_settings(), "ldap", {"ca_pem": "-----BEGIN CERTIFICATE-----\nxx"})
    assert exc.value.problems[0]["field"] == "ca_pem"
    context = tls_context(None, pem, verify=True)
    assert context.get_ca_certs()


def test_el_aviso_de_variables_ignoradas_no_muestra_secretos() -> None:
    env = make_settings(llm={"base_url": "http://llm", "api_key": "sk-entorno"})
    box = _box()
    stored = {"llm": {"api_key": box.encrypt("sk-otra", rs.purpose("llm", "api_key"))}}

    ignored = rs.ignored_env(env, stored, box)

    variables = {i.variable for i in ignored}
    assert {"CM_LLM__API_KEY", "CM_LLM__BASE_URL"} <= variables
    assert "sk-" not in repr(ignored)
