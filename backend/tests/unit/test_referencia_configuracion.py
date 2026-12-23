"""La referencia de configuración (``docs/configuracion.md``) está al día y completa."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from cuadro_mando.config_reference import (
    COMPOSE_VARIABLES,
    END,
    IMAGE_VARIABLES,
    START,
    main,
    reference_markdown,
    render,
    variables,
)

ROOT = Path(__file__).parents[3]
DOC = ROOT / "docs" / "configuracion.md"
#: Los compose del despliegue (los de deploy/tests son solo para las pruebas).
COMPOSE_FILES = [ROOT / "compose.yaml", ROOT / "compose.oracle.yaml"]


def test_la_referencia_esta_al_dia() -> None:
    document = DOC.read_text(encoding="utf-8")
    assert render(document) == document, "Regenera docs/configuracion.md con: make docs-config"


def test_todas_las_variables_tienen_descripcion() -> None:
    sin = [name for name, field in variables().items() if not field.description]
    assert not sin, f"Añade description=… en config.py a: {', '.join(sin)}"
    assert len(variables()) > 100
    for name in variables():
        assert f"| `{name}` |" in reference_markdown()


def test_env_example_solo_usa_variables_documentadas() -> None:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    names = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", text, re.MULTILINE))
    assert "CM_LDAP__URLS" in names
    desconocidas = names - set(variables()) - set(COMPOSE_VARIABLES)
    assert not desconocidas, f"Variables de .env.example que no existen: {desconocidas}"


def test_compose_solo_usa_variables_documentadas() -> None:
    used: set[str] = set()
    for path in COMPOSE_FILES:
        used |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", path.read_text(encoding="utf-8")))
    assert "HTTP_PORT" in used
    desconocidas = used - set(variables()) - set(COMPOSE_VARIABLES)
    assert not desconocidas, f"Añade a COMPOSE_VARIABLES (config_reference.py): {desconocidas}"
    sobrantes = set(COMPOSE_VARIABLES) - used
    assert not sobrantes, f"COMPOSE_VARIABLES que ya no usa compose: {sobrantes}"


def test_las_variables_de_las_imagenes_estan_documentadas() -> None:
    entrypoint = (ROOT / "deploy" / "docker" / "backend-entrypoint.sh").read_text(encoding="utf-8")
    nginx = (ROOT / "deploy" / "nginx" / "default.conf.template").read_text(encoding="utf-8")
    used = set(re.findall(r"\$\{(CM_[A-Z0-9_]+)", entrypoint)) | {"API_UPSTREAM"}
    assert "API_UPSTREAM" in nginx
    assert {"CM_MIGRATE_ON_START", "CM_EXTRA_CA_DIR"} <= used
    assert used == set(IMAGE_VARIABLES)
    assert not set(IMAGE_VARIABLES) & set(variables())


def test_render_sustituye_solo_lo_generado(tmp_path: Path) -> None:
    doc = tmp_path / "configuracion.md"
    doc.write_text(f"# Título\n\nA mano.\n\n{START}\nviejo\n{END}\n\nFinal.\n", encoding="utf-8")
    assert main([str(doc)]) == 0
    text = doc.read_text(encoding="utf-8")
    assert text.startswith("# Título\n\nA mano.\n\n")
    assert text.endswith(f"{END}\n\nFinal.\n")
    assert "viejo" not in text
    assert "`CM_LDAP__URLS`" in text
    assert render(text) == text
    assert main([]) == 2


def test_render_exige_las_marcas() -> None:
    with pytest.raises(ValueError, match="marcas"):
        render("# Sin marcas\n")
