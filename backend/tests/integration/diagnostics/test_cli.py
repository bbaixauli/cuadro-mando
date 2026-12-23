"""``cuadro-mando-diag`` contra la BBDD interna, Redis y OpenLDAP de pruebas."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from sqlalchemy import Engine

from cuadro_mando.diagnostics import cli
from tests.support.containers import DbParams, LdapParams

pytestmark = pytest.mark.integration


@pytest.fixture
def env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    internal_db: DbParams,
    redis_url: str,
    migrated_engine: Engine,
) -> pytest.MonkeyPatch:
    monkeypatch.chdir(tmp_path)  # sin .env del repositorio
    for name, value in {
        "CM_DATABASE__URL": internal_db.sqlalchemy_url,
        "CM_REDIS__URL": redis_url,
        "CM_STORAGE__PATH": str(tmp_path / "datasets"),
        "CM_SECRETS__MASTER_KEY": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
    }.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


def _run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    code = cli.main(list(args), out=out)
    return code, out.getvalue()


def test_apartados_de_la_aplicacion(env: pytest.MonkeyPatch) -> None:
    code, salida = _run("--only", "database", "storage", "secrets", "redis")

    assert code == 0, salida
    assert "✔ BBDD interna" in salida
    assert "✔ Redis" in salida
    assert salida.rstrip().endswith("Todo correcto.")


def test_sin_workers_falla_con_pista(env: pytest.MonkeyPatch) -> None:
    code, salida = _run("--only", "processes")

    assert code == 1
    assert "[WORKER-ninguno]" in salida
    assert "→ Las ejecuciones" in salida
    assert "Con errores: Workers y planificador." in salida


def test_json(env: pytest.MonkeyPatch) -> None:
    code, salida = _run("--only", "database", "--json")

    assert code == 0
    resultado = json.loads(salida)
    assert resultado["ok"] is True
    assert [s["key"] for s in resultado["sections"]] == ["database"]
    assert resultado["sections"][0]["steps"][0]["status"] == "ok"


def test_configuracion_no_valida(env: pytest.MonkeyPatch) -> None:
    env.setenv("CM_LDAP__ENABLED", "true")  # sin CM_LDAP__URLS

    code, salida = _run()

    assert code == 2
    assert "La configuración no es válida" in salida
    assert "CM_LDAP" in salida


def test_usuario_ldap_con_contrasena(env: pytest.MonkeyPatch, ldap_server: LdapParams) -> None:
    assert ldap_server.tls_port is not None
    for name, value in {
        "CM_LDAP__ENABLED": "true",
        "CM_LDAP__URLS": f"ldaps://{ldap_server.host}:{ldap_server.tls_port}",
        "CM_LDAP__CA_FILE": str(ldap_server.ca_file),
        "CM_LDAP__BIND_DN": ldap_server.bind_dn,
        "CM_LDAP__BIND_PASSWORD": ldap_server.bind_password,
        "CM_LDAP__USER_SEARCH_BASE": f"ou=usuarios,{ldap_server.base_dn}",
        "CM_LDAP__GROUP_SEARCH_BASE": f"ou=grupos,{ldap_server.base_dn}",
    }.items():
        env.setenv(name, value)
    env.setattr("getpass.getpass", lambda _prompt: "mala")

    code, salida = _run("--only", "ldap", "--ldap-user", "ana", "--ask-password")

    assert code == 1
    assert "LDAP (ana)" in salida
    assert "[LDAP-49]" in salida
