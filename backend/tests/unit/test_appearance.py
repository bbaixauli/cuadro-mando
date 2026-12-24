"""Apariencia (#96): modelo, valores por defecto, contraste e imágenes."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from cuadro_mando import appearance as ap

PLAN = Path(__file__).parents[3] / "docs" / "plan-estilos.md"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
SVG = b'<?xml version="1.0"?>\n<!-- escudo -->\n<svg xmlns="http://www.w3.org/2000/svg"></svg>'


def valladolid() -> dict[str, object]:
    """El JSON de la documentación (docs/plan-estilos.md), para que no se quede atrás."""
    block = re.search(r"```json\n(.*?)```", PLAN.read_text(encoding="utf-8"), re.S)
    assert block
    return json.loads(block.group(1))  # type: ignore[no-any-return]


def test_los_valores_por_defecto_cumplen_aa() -> None:
    assert ap.contrast_problems(ap.Appearance()) == []


def test_los_valores_del_ayuntamiento_son_validos_y_cumplen_aa() -> None:
    config = ap.Appearance.model_validate(valladolid())

    assert config.colors.light.marca == "#980046"
    assert config.colors.dark.marca == "#f08db8"
    assert config.header == "brand"
    assert ap.contrast_problems(config) == []


def test_contraste_de_wcag() -> None:
    assert ap.contrast("#ffffff", "#000000") == pytest.approx(21)
    assert ap.contrast("#868e96", "#ffffff") == pytest.approx(3.32, abs=0.01)
    assert ap.contrast("#980046", "#ffffff") == pytest.approx(8.67, abs=0.01)


def test_detecta_los_pares_sin_contraste() -> None:
    light = ap.DEFAULT_LIGHT.model_copy(update={"texto_secundario": "#868e96", "foco": "#eeeeee"})
    config = ap.Appearance(colors=ap.Colors(light=light))

    problems = {(p.scheme, p.color, p.background) for p in ap.contrast_problems(config)}
    assert problems == {
        ("light", "texto_secundario", "fondo"),
        ("light", "texto_secundario", "fondo_alt"),
        ("light", "foco", "fondo"),
    }
    first = ap.contrast_problems(config)[0].as_dict()
    assert first == {
        "scheme": "light",
        "color": "texto-secundario",
        "background": "fondo",
        "ratio": 3.32,
        "minimum": 4.5,
    }


def test_el_modo_oscuro_solo_se_comprueba_si_se_ofrece() -> None:
    dark = ap.DEFAULT_DARK.model_copy(update={"texto": "#333333"})
    con_oscuro = ap.Appearance(colors=ap.Colors(dark=dark))
    solo_claro = con_oscuro.model_copy(update={"color_scheme": "light"})

    assert [p.scheme for p in ap.contrast_problems(con_oscuro)] == ["dark"] * 3
    assert ap.contrast_problems(solo_claro) == []


def test_colores_con_los_nombres_del_manual() -> None:
    dumped = ap.Appearance().model_dump(mode="json", by_alias=True)
    assert "marca-oscuro" in dumped["colors"]["light"]
    assert (
        ap.Palette.model_validate({**dumped["colors"]["light"], "marca": "#ABCDEF"}).marca
        == "#abcdef"
    )

    with pytest.raises(ValidationError):
        ap.Palette.model_validate({**dumped["colors"]["light"], "marca": "rojo"})
    with pytest.raises(ValidationError):
        ap.Appearance.model_validate({"desconocido": 1})


def test_valida_tipografias_y_enlaces() -> None:
    with pytest.raises(ValidationError):
        ap.Appearance(font_family="Arial; } body { display: none")
    with pytest.raises(ValidationError):
        ap.Footer(accessibility_url="javascript:alert(1)")
    footer = ap.Footer(accessibility_url="/accesibilidad", support_url=" mailto:cau@ejemplo.es ")
    assert footer.support_url == "mailto:cau@ejemplo.es"
    assert ap.Appearance(organization="  ").organization is None


def test_campos_cambiados() -> None:
    before = ap.Appearance()
    light = ap.DEFAULT_LIGHT.model_copy(update={"marca": "#980046"})
    after = ap.Appearance(app_name="Datos", colors=ap.Colors(light=light))

    assert ap.changed_fields(before, after) == ["app_name", "colors.light.marca"]


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (PNG, "image/png"),
        (b"RIFF\0\0\0\0WEBPVP8 ", "image/webp"),
        (SVG, "image/svg+xml"),
        (b"\xef\xbb\xbf<svg viewBox='0 0 1 1'/>", "image/svg+xml"),
    ],
)
def test_reconoce_el_formato_por_el_contenido(data: bytes, content_type: str) -> None:
    assert ap.Image.validate(ap.ImageKind.LOGO_LIGHT, data).content_type == content_type


@pytest.mark.parametrize(
    ("kind", "data", "message"),
    [
        (ap.ImageKind.LOGO_LIGHT, b"", "vacío"),
        (ap.ImageKind.LOGO_LIGHT, b"GIF89a", "Formato no admitido"),
        (ap.ImageKind.LOGO_LIGHT, b"<html><svg></svg></html>", "Formato no admitido"),
        (ap.ImageKind.FAVICON, b"RIFF\0\0\0\0WEBPVP8 ", "SVG o PNG"),
        (ap.ImageKind.LOGO_DARK, PNG + b"\0" * ap.MAX_IMAGE_BYTES, "256 KB"),
        (ap.ImageKind.LOGO_DARK, b"<svg><script>alert(1)</script></svg>", "scripts"),
        (ap.ImageKind.LOGO_DARK, b'<svg onload="alert(1)"></svg>', "scripts"),
    ],
)
def test_rechaza_imagenes_no_validas(kind: ap.ImageKind, data: bytes, message: str) -> None:
    with pytest.raises(ap.InvalidImageError, match=message):
        ap.Image.validate(kind, data)


def test_imagen_guardada_ida_y_vuelta() -> None:
    image = ap.Image.validate(ap.ImageKind.FAVICON, SVG)
    assert ap.Image.from_stored(image.stored()) == image
    assert image.stored()["sha256"] == image.sha256
