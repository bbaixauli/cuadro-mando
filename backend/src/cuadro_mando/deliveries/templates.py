"""Plantillas de los envíos: nombre del fichero, asunto y texto del correo (#100).

Variables: ``{consulta}``, ``{fecha}`` (con formato opcional, ``{fecha:%Y%m%d}``), ``{filas}`` y
el valor de cada parámetro de la planificación, ``{param.provincia}``. ``{{`` y ``}}`` escriben
una llave.

En los nombres de fichero, cada valor se limpia para que no pueda cambiar de carpeta ni llevar
caracteres que los sistemas de ficheros no admiten.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

VARIABLES = ("consulta", "fecha", "filas", "param.<nombre>")

_PATTERN = re.compile(r"\{\{|\}\}|\{([^{}:]*)(?::([^{}]*))?\}")
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]+')
MAX_FILE_NAME = 200


class TemplateError(ValueError):
    """Plantilla no válida: variable desconocida, formato de fecha incorrecto o llave suelta."""


class Mode(StrEnum):
    FILE = "file"
    """Nombre de fichero: valores limpios, fecha ``20261224-0930`` por defecto."""
    SUBJECT = "subject"
    """Una línea: sin saltos (no pueden añadir cabeceras al correo)."""
    TEXT = "text"


_DATE_FORMATS = {
    Mode.FILE: "%Y%m%d-%H%M",
    Mode.SUBJECT: "%d/%m/%Y %H:%M",
    Mode.TEXT: "%d/%m/%Y %H:%M",
}


@dataclass(frozen=True, slots=True)
class TemplateContext:
    query: str
    when: dt.datetime
    """Hora de la ejecución en la zona horaria de los workers."""
    rows: int | None = None
    params: dict[str, Any] = field(default_factory=dict)


def _value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list | tuple):
        return "-".join(_value(v) for v in value)
    if isinstance(value, bool):
        return "sí" if value else "no"
    return str(value)


def clean_part(value: str) -> str:
    """Trozo de nombre de fichero seguro: sin separadores, controles ni puntos al principio."""
    value = unicodedata.normalize("NFC", value)
    value = _UNSAFE.sub("-", value)
    value = re.sub(r"\.{2,}", ".", value)
    return value.strip(" .")


def _replace(match: re.Match[str], ctx: TemplateContext, mode: Mode) -> str:
    whole = match.group(0)
    if whole in {"{{", "}}"}:
        return whole[0]
    name, fmt = match.group(1).strip(), match.group(2)
    if name == "consulta" and fmt is None:
        text = ctx.query
    elif name == "fecha":
        text = _date(ctx.when, _DATE_FORMATS[mode] if fmt is None else fmt)
    elif name == "filas" and fmt is None:
        text = "" if ctx.rows is None else str(ctx.rows)
    elif name.startswith("param.") and fmt is None:
        key = name.removeprefix("param.")
        if key not in ctx.params:
            raise TemplateError(f"La planificación no tiene el parámetro «{key}»")
        text = _value(ctx.params[key])
    else:
        raise TemplateError(f"Variable desconocida: {whole}")
    if mode == Mode.FILE:
        return clean_part(text)
    if mode == Mode.SUBJECT:
        return re.sub(r"[\r\n]+", " ", text)
    return text


def _date(when: dt.datetime, fmt: str) -> str:
    if not fmt.strip() or "%" not in fmt:
        raise TemplateError(f"Formato de fecha no válido: «{fmt}» (p. ej. %Y%m%d)")
    try:
        return when.strftime(fmt)
    except ValueError as exc:
        raise TemplateError(f"Formato de fecha no válido: «{fmt}»") from exc


def _check_braces(template: str) -> None:
    rest = _PATTERN.sub("", template)
    if "{" in rest or "}" in rest:
        raise TemplateError("Hay una llave sin cerrar; para escribir una, usa {{ o }}")


def render(template: str, ctx: TemplateContext, mode: Mode) -> str:
    """Plantilla con las variables sustituidas (``TemplateError`` si no es válida)."""
    _check_braces(template)
    text = _PATTERN.sub(lambda m: _replace(m, ctx, mode), template)
    if mode == Mode.FILE:
        text = clean_part(text)[:MAX_FILE_NAME]
        if not text:
            raise TemplateError("El nombre del fichero queda vacío")
    elif mode == Mode.SUBJECT:
        text = re.sub(r"[\r\n]+", " ", text).strip()
    return text


def check(template: str, params: Iterable[str], mode: Mode) -> None:
    """Valida la plantilla al guardar el envío, con valores de ejemplo."""
    sample = TemplateContext(
        query="consulta",
        when=dt.datetime(2026, 1, 31, 9, 30, tzinfo=dt.UTC),
        rows=1,
        params=dict.fromkeys(params, "valor"),
    )
    render(template, sample, mode)


def render_folder(template: str, ctx: TemplateContext) -> list[str]:
    """Subcarpeta (``ventas/{param.provincia}/{fecha:%Y}``) como lista de nombres limpios.

    Se parte por ``/`` o ``\\`` antes de sustituir: un valor no puede añadir ni subir carpetas, y
    los trozos que quedan vacíos (o ``..``) se descartan.
    """
    parts = []
    for raw in re.split(r"[\\/]+", template):
        if not raw.strip():
            continue
        _check_braces(raw)
        text = clean_part(_PATTERN.sub(lambda m: _replace(m, ctx, Mode.FILE), raw))
        if text:
            parts.append(text[:MAX_FILE_NAME])
    return parts


def check_folder(template: str, params: Iterable[str]) -> None:
    """Valida la plantilla de la subcarpeta al guardar el envío."""
    sample = TemplateContext(
        query="consulta",
        when=dt.datetime(2026, 1, 31, 9, 30, tzinfo=dt.UTC),
        rows=1,
        params=dict.fromkeys(params, "valor"),
    )
    render_folder(template, sample)
