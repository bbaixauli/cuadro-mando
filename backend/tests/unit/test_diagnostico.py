"""Catálogo de errores, su documentación y la revisión de la configuración al arrancar."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from cuadro_mando.config import Settings
from cuadro_mando.diagnostics import catalog
from cuadro_mando.diagnostics import config as config_module
from cuadro_mando.diagnostics.catalog import CATALOG, STEP_CODES, Kind, catalog_markdown, explain
from cuadro_mando.diagnostics.config import Level, config_issues
from tests.unit.api.conftest import make_settings

DIAGNOSTICS = Path(catalog.__file__).parent
DOC = Path(__file__).parents[3] / "docs" / "errores-conocidos.md"


def test_la_documentacion_esta_al_dia() -> None:
    assert DOC.read_text(encoding="utf-8") == catalog_markdown(), (
        "Regenera docs/errores-conocidos.md: uv run cuadro-mando-diag --catalog > "
        "../docs/errores-conocidos.md"
    )


def test_todos_los_codigos_estan_documentados() -> None:
    documented = set(STEP_CODES) | {e.code for e in CATALOG}
    used: set[str] = set()
    for source in DIAGNOSTICS.glob("*.py"):
        used |= set(re.findall(r'code="([^"]+)"', source.read_text(encoding="utf-8")))
    # Los códigos con valores (f"LDAP-{n}", f"LLM-{status}") se documentan con un comodín.
    assert used - documented == set()


@pytest.mark.parametrize(
    ("message", "kind", "code"),
    [
        (
            "DPY-6005: cannot connect\nDPY-6001: Service ORCL is not registered",
            Kind.ORACLE,
            "ORA-12514",
        ),
        ("ORA-01017: invalid username/password; logon denied", Kind.ORACLE, "ORA-01017"),
        (
            "80090308: LdapErr: DSID-0C09044E, comment: AcceptSecurityContext error, data 775",
            Kind.LDAP,
            "AD-775",
        ),
        ("[Errno 111] Connection refused", Kind.LLM, "TCP-rechazada"),
    ],
)
def test_explica_errores_habituales(message: str, kind: Kind, code: str) -> None:
    found = explain(message, kind)
    assert found is not None
    assert found.code == code


def _settings(**values: object) -> Settings:
    return make_settings(
        secrets={"master_key": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="}, **values
    )


def test_configuracion_correcta_sin_avisos() -> None:
    assert config_issues(_settings()) == []


def test_avisos_de_configuracion(tmp_path: Path) -> None:
    settings = _settings(
        ldap={
            "enabled": True,
            "urls": ["ldap://dc1.empresa.local"],
            "bind_dn": "cn=x",
            "bind_password": "y",
            "user_search_base": "dc=empresa",
        },
        llm={"enabled": True, "base_url": "https://litellm.empresa.local/v1", "model": "general"},
    )

    issues = {i.area: i for i in config_issues(settings)}

    assert issues["ldap"].level == Level.WARNING
    assert "sin cifrar" in issues["ldap"].message
    assert issues["llm"].level == Level.ERROR
    assert issues["llm"].hint is not None
    assert issues["llm"].hint.endswith("https://litellm.empresa.local")


def test_sin_clave_maestra() -> None:
    issues = config_issues(make_settings())

    assert [(i.area, i.level) for i in issues] == [("secrets", Level.WARNING)]


def test_al_arrancar_se_registran_los_avisos(monkeypatch: pytest.MonkeyPatch) -> None:
    registrados: list[tuple[str, dict[str, object]]] = []

    class Log:
        def warning(self, event: str, **kw: object) -> None:
            registrados.append(("warning", kw))

        def error(self, event: str, **kw: object) -> None:
            registrados.append(("error", kw))

    monkeypatch.setattr(config_module, "log", Log())
    settings = _settings(llm={"enabled": True, "base_url": "http://litellm/v1", "model": "general"})

    issues = config_module.log_config_issues(settings)

    assert len(issues) == 1
    assert registrados[0][0] == "error"
    assert registrados[0][1]["area"] == "llm"
