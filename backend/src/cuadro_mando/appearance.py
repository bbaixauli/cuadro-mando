"""Apariencia de la aplicación: identidad, colores, tipografía, cabecera, pie y logos (#96).

Se guarda en ``app_config``: la fila ``appearance`` con la configuración y una fila por imagen
(``appearance.logo_light``, ``appearance.logo_dark``, ``appearance.favicon``). Sin fila, se usan
los valores por defecto, que son los del tema de la interfaz y cumplen WCAG 2.1 AA.

Los nombres de los colores son los tokens del manual de estilos (``marca``, ``texto``…). Al
guardar se comprueba su contraste con la fórmula de WCAG 2.1 (ver ``contrast_problems``).
"""

from __future__ import annotations

import base64
import hashlib
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.db.models import AppConfig

CONFIG_NAME = "appearance"
MAX_IMAGE_BYTES = 256 * 1024

HexColor = Annotated[
    str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$", to_lower=True, strip_whitespace=True)
]
# Pila de fuentes CSS: nombres, comillas, comas y guiones; nada que cierre la declaración.
FontStack = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=300, strip_whitespace=True, pattern=r"""^[\w\s"',.-]+$"""
    ),
]
ShortText = Annotated[str, StringConstraints(max_length=200, strip_whitespace=True)]
_URL = re.compile(r"^(https?://\S+|/\S*|mailto:\S+)$")


def url(value: str | None) -> str | None:
    """Valida un enlace: http(s)://, mailto: o una ruta; vacío ⇒ ``None``."""
    if value is None or not value.strip():
        return None
    value = value.strip()
    if not _URL.match(value):
        raise ValueError("Debe ser una URL http(s)://, mailto: o una ruta que empiece por /")
    return value


class Palette(BaseModel):
    """Colores de un modo (claro u oscuro), con los nombres del manual de estilos."""

    model_config = ConfigDict(
        extra="forbid", alias_generator=lambda name: name.replace("_", "-"), populate_by_name=True
    )

    marca: HexColor = Field(description="Cabecera de color, botón principal, elementos activos.")
    marca_oscuro: HexColor = Field(description="Hover del botón principal.")
    enlace: HexColor = Field(description="Enlaces.")
    marca_suave: HexColor = Field(description="Menú activo y fila seleccionada (solo fondo).")
    texto: HexColor = Field(description="Texto principal.")
    texto_secundario: HexColor = Field(description="Ayudas y metadatos.")
    borde_control: HexColor = Field(description="Borde de campos y casillas.")
    fondo: HexColor = Field(description="Fondo de página.")
    fondo_alt: HexColor = Field(description="Paneles y cabecera de tabla.")
    foco: HexColor = Field(description="Anillo de foco.")
    error: HexColor
    exito: HexColor
    aviso: HexColor
    info: HexColor


DEFAULT_LIGHT = Palette(
    marca="#1971c2",
    marca_oscuro="#1864ab",
    enlace="#1864ab",
    marca_suave="#e7f5ff",
    texto="#212529",
    texto_secundario="#5c636a",
    borde_control="#868e96",
    fondo="#ffffff",
    fondo_alt="#f8f9fa",
    foco="#005fcc",
    error="#b3261e",
    exito="#1e6b3a",
    aviso="#8a5a00",
    info="#0b5c8a",
)
DEFAULT_DARK = Palette(
    marca="#4dabf7",
    marca_oscuro="#74c0fc",
    enlace="#74c0fc",
    marca_suave="#1c3a55",
    texto="#e9ecef",
    texto_secundario="#a6a7ab",
    borde_control="#6b7078",
    fondo="#242424",
    fondo_alt="#2e2e2e",
    foco="#74c0fc",
    error="#ff8787",
    exito="#69db7c",
    aviso="#ffd43b",
    info="#66d9e8",
)


class Colors(BaseModel):
    model_config = ConfigDict(extra="forbid")

    light: Palette = DEFAULT_LIGHT
    dark: Palette = DEFAULT_DARK


class Radius(BaseModel):
    model_config = ConfigDict(extra="forbid")

    controls: int = Field(default=4, ge=0, le=16, description="Campos y botones (px).")
    cards: int = Field(default=8, ge=0, le=24, description="Tarjetas y diálogos (px).")


class Footer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unit: ShortText | None = Field(default=None, description="Unidad responsable.")
    accessibility_url: str | None = Field(default=None, description="Declaración de accesibilidad.")
    support_text: ShortText | None = Field(default=None, description="Canal de soporte.")
    support_url: str | None = None

    @field_validator("accessibility_url", "support_url")
    @classmethod
    def _check_url(cls, value: str | None) -> str | None:
        return url(value)


class Appearance(BaseModel):
    """Configuración de la apariencia. Los campos que faltan toman el valor por defecto."""

    model_config = ConfigDict(extra="forbid")

    app_name: Annotated[
        str, StringConstraints(min_length=1, max_length=60, strip_whitespace=True)
    ] = "Cuadro de mando"
    subtitle: ShortText | None = "Cuadros de mando y explotación de información"
    organization: ShortText | None = Field(
        default=None,
        description="Para el título de la pestaña (página, aplicación y organización).",
    )
    header: Literal["light", "brand"] = Field(
        default="light", description="Cabecera clara o con el color de marca y el logo en negativo."
    )
    color_scheme: Literal["auto", "light"] = Field(
        default="auto", description="Claro u oscuro según el sistema, o solo claro."
    )
    font_family: FontStack = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
    font_family_mono: FontStack = (
        'ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace'
    )
    radius: Radius = Radius()
    colors: Colors = Colors()
    footer: Footer = Footer()
    login_notice: (
        Annotated[str, StringConstraints(max_length=500, strip_whitespace=True)] | None
    ) = Field(default=None, description="Aviso de la pantalla de acceso.")

    @field_validator("subtitle", "organization", "login_notice")
    @classmethod
    def _empty_is_none(cls, value: str | None) -> str | None:
        return value or None


# --- Contraste (WCAG 2.1) ---------------------------------------------------------------------


def _channel(value: int) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: PLR2004


def luminance(color: str) -> float:
    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


TEXT = 4.5
NON_TEXT = 3.0

# (color, fondo, mínimo): el texto 4,5:1 (WCAG 1.4.3) y bordes, foco y marca 3:1 (1.4.11).
_RULES: list[tuple[str, str, float]] = [
    *[
        (t, bg, TEXT)
        for t in ("texto", "texto_secundario", "enlace")
        for bg in ("fondo", "fondo_alt")
    ],
    *[(t, "fondo", TEXT) for t in ("error", "exito", "aviso", "info")],
    ("texto", "marca_suave", TEXT),
    ("borde_control", "fondo", NON_TEXT),
    ("foco", "fondo", NON_TEXT),
    ("marca", "fondo", NON_TEXT),
]


@dataclass(frozen=True, slots=True)
class ContrastProblem:
    scheme: str
    color: str
    background: str
    ratio: float
    minimum: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "scheme": self.scheme,
            "color": self.color.replace("_", "-"),
            "background": self.background.replace("_", "-"),
            "ratio": round(self.ratio, 2),
            "minimum": self.minimum,
        }


def contrast_problems(appearance: Appearance) -> list[ContrastProblem]:
    """Pares de colores por debajo del mínimo de WCAG 2.1 AA. Solo se comprueba el modo oscuro
    si la aplicación lo ofrece."""
    schemes = {"light": appearance.colors.light}
    if appearance.color_scheme == "auto":
        schemes["dark"] = appearance.colors.dark
    problems = []
    for scheme, palette in schemes.items():
        for color, background, minimum in _RULES:
            ratio = contrast(getattr(palette, color), getattr(palette, background))
            if ratio < minimum:
                problems.append(ContrastProblem(scheme, color, background, ratio, minimum))
    return problems


# --- Imágenes ---------------------------------------------------------------------------------


class ImageKind(StrEnum):
    LOGO_LIGHT = "logo_light"
    """Logo para fondo claro (cabecera clara y pantalla de acceso)."""
    LOGO_DARK = "logo_dark"
    """Logo en negativo, para la cabecera de color y el modo oscuro."""
    FAVICON = "favicon"


_ALLOWED: dict[ImageKind, frozenset[str]] = {
    ImageKind.LOGO_LIGHT: frozenset({"image/svg+xml", "image/png", "image/webp"}),
    ImageKind.LOGO_DARK: frozenset({"image/svg+xml", "image/png", "image/webp"}),
    ImageKind.FAVICON: frozenset({"image/svg+xml", "image/png"}),
}
_SVG_START = re.compile(
    rb"^\s*(<\?xml[^>]*>\s*)?(<!--.*?-->\s*|<!DOCTYPE[^>]*>\s*)*<svg[\s>]", re.S
)
_SVG_ACTIVE = re.compile(rb"<script|<foreignObject|\son[a-z]+\s*=|javascript:", re.I)


class InvalidImageError(ValueError):
    pass


def sniff(data: bytes) -> str:
    """Tipo de la imagen por su contenido (no por la extensión ni la cabecera)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if _SVG_START.match(data.removeprefix(b"\xef\xbb\xbf")[:4096]):
        return "image/svg+xml"
    raise InvalidImageError("Formato no admitido: usa SVG, PNG o WebP")


@dataclass(frozen=True, slots=True)
class Image:
    content_type: str
    data: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    @classmethod
    def validate(cls, kind: ImageKind, data: bytes) -> Image:
        if not data:
            raise InvalidImageError("El fichero está vacío")
        if len(data) > MAX_IMAGE_BYTES:
            raise InvalidImageError(f"La imagen ocupa más de {MAX_IMAGE_BYTES // 1024} KB")
        content_type = sniff(data)
        if content_type not in _ALLOWED[kind]:
            raise InvalidImageError("El favicon debe ser SVG o PNG")
        if content_type == "image/svg+xml" and _SVG_ACTIVE.search(data):
            # La interfaz lo pinta con <img> (no ejecuta nada), pero no se guarda contenido activo.
            raise InvalidImageError("El SVG no puede tener scripts ni manejadores de eventos")
        return cls(content_type, data)

    def stored(self) -> dict[str, Any]:
        return {
            "content_type": self.content_type,
            "data": base64.b64encode(self.data).decode(),
            "sha256": self.sha256,
        }

    @classmethod
    def from_stored(cls, value: dict[str, Any]) -> Image:
        return cls(value["content_type"], base64.b64decode(value["data"]))


def _image_row(kind: ImageKind) -> str:
    return f"{CONFIG_NAME}.{kind.value}"


# --- Lectura y escritura ----------------------------------------------------------------------


def load(db: Session) -> Appearance:
    row = db.get(AppConfig, CONFIG_NAME)
    if row is None:
        return Appearance()
    # Una versión anterior pudo guardar campos que ya no existen: se ignoran en lugar de fallar.
    known = {k: v for k, v in row.value.items() if k in Appearance.model_fields}
    return Appearance.model_validate(known)


def save(db: Session, appearance: Appearance) -> None:
    value = appearance.model_dump(mode="json", by_alias=True)
    row = db.get(AppConfig, CONFIG_NAME)
    if row is None:
        db.add(AppConfig(name=CONFIG_NAME, value=value, description="Apariencia de la aplicación"))
    else:
        row.value = value


def reset(db: Session) -> None:
    row = db.get(AppConfig, CONFIG_NAME)
    if row is not None:
        db.delete(row)


def changed_fields(before: Appearance, after: Appearance) -> list[str]:
    """Rutas de los valores que cambian (``colors.light.marca``…), para la auditoría."""
    return _changed_paths("", before.model_dump(mode="json"), after.model_dump(mode="json"))


def _changed_paths(prefix: str, old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    paths = []
    for key, value in old.items():
        if value == new[key]:
            continue
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            paths += _changed_paths(f"{path}.", value, new[key])
        else:
            paths.append(path)
    return paths


def load_image(db: Session, kind: ImageKind) -> Image | None:
    row = db.get(AppConfig, _image_row(kind))
    return Image.from_stored(row.value) if row is not None else None


def image_hashes(db: Session) -> dict[ImageKind, str | None]:
    names = [_image_row(k) for k in ImageKind]
    rows = {row.name: row for row in db.scalars(select(AppConfig).where(AppConfig.name.in_(names)))}
    return {
        kind: (row.value.get("sha256") if (row := rows.get(_image_row(kind))) else None)
        for kind in ImageKind
    }


def save_image(db: Session, kind: ImageKind, image: Image) -> None:
    row = db.get(AppConfig, _image_row(kind))
    if row is None:
        db.add(AppConfig(name=_image_row(kind), value=image.stored(), description=f"Imagen {kind}"))
    else:
        row.value = image.stored()


def delete_image(db: Session, kind: ImageKind) -> bool:
    row = db.get(AppConfig, _image_row(kind))
    if row is None:
        return False
    db.delete(row)
    return True
