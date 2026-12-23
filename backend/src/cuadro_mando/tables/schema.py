"""Definición de las tablas internas (columnas, tipos y clave) y validación de sus filas.

Los valores se guardan en JSON: texto, números y booleanos tal cual, y las fechas en ISO 8601.
La conversión es tolerante con lo que llega de ficheros CSV o Excel en castellano (``1,5``,
``31/12/2026``, ``sí``…).
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
import math
import re
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, Self

import pyarrow as pa
from pydantic import BaseModel, Field, field_validator, model_validator

COLUMN_NAME = r"^[A-Za-z_][A-Za-z0-9_]*$"
MAX_COLUMNS = 100
MAX_KEY_COLUMNS = 5
MAX_TEXT = 4000
MAX_ROW_KEY = 1000


class TableColumnType(StrEnum):
    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"


ARROW_TYPES: dict[TableColumnType, pa.DataType] = {
    TableColumnType.STRING: pa.string(),
    TableColumnType.INTEGER: pa.int64(),
    TableColumnType.NUMBER: pa.float64(),
    TableColumnType.BOOLEAN: pa.bool_(),
    TableColumnType.DATE: pa.date32(),
    TableColumnType.DATETIME: pa.timestamp("us"),
}


class TableColumn(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=64, pattern=COLUMN_NAME)]
    type: TableColumnType = TableColumnType.STRING
    label: Annotated[str, Field(max_length=200)] | None = None
    required: bool = False
    """Obligatoria (las columnas clave lo son siempre)."""


class TableDefinition(BaseModel):
    columns: Annotated[list[TableColumn], Field(min_length=1, max_length=MAX_COLUMNS)]
    key_columns: Annotated[list[str], Field(min_length=1, max_length=MAX_KEY_COLUMNS)]
    """Columnas que identifican cada fila (sin repetidos)."""

    @field_validator("key_columns")
    @classmethod
    def _unique_key(cls, value: list[str]) -> list[str]:
        if len({v.lower() for v in value}) != len(value):
            raise ValueError("La clave tiene columnas repetidas")
        return value

    @model_validator(mode="after")
    def _check(self) -> Self:
        names = [c.name.lower() for c in self.columns]
        repeated = sorted({n for n in names if names.count(n) > 1})
        if repeated:
            raise ValueError(f"Columnas repetidas: {', '.join(repeated)}")
        by_name = {c.name.lower(): c for c in self.columns}
        for i, key in enumerate(self.key_columns):
            column = by_name.get(key.lower())
            if column is None:
                raise ValueError(f"La columna clave {key} no existe")
            self.key_columns[i] = column.name
            column.required = True
        return self

    def column(self, name: str) -> TableColumn | None:
        return next((c for c in self.columns if c.name.lower() == name.lower()), None)

    def arrow_schema(self) -> pa.Schema:
        return pa.schema([pa.field(c.name, ARROW_TYPES[c.type]) for c in self.columns])


class CellError(ValueError):
    """Valor que no se puede convertir al tipo de la columna."""


_TRUE = {"true", "1", "sí", "si", "s", "yes", "y", "verdadero", "x"}
_FALSE = {"false", "0", "no", "n", "falso"}
_THOUSANDS = re.compile(r"^-?\d{1,3}(\.\d{3})+$")
_DMY = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$")


def _number_text(text: str) -> str:
    """``1.234,5`` / ``1234,5`` → ``1234.5``; ``1,234.5`` → ``1234.5``."""
    text = text.replace(" ", "").replace("\u00a0", "")
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            return text.replace(".", "").replace(",", ".")
        return text.replace(",", "")
    if "," in text:
        return text.replace(",", ".")
    return text


def _parse_datetime(text: str) -> dt.datetime:
    match = _DMY.match(text)
    if match:
        day, month, year, hour, minute, second = match.groups()
        return dt.datetime(  # noqa: DTZ001 (fechas sin zona, como en Parquet)
            int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0)
        )
    return _naive(dt.datetime.fromisoformat(text))


def _naive(value: dt.datetime) -> dt.datetime:
    """Sin zona horaria (las que la traen se pasan a UTC)."""
    if value.tzinfo is not None:
        value = value.astimezone(dt.UTC).replace(tzinfo=None)
    return value


def _string(raw: Any) -> str:
    text = raw if isinstance(raw, str) else _to_text(raw)
    if len(text) > MAX_TEXT:
        raise CellError(f"texto de más de {MAX_TEXT} caracteres")
    return text


def _integer(raw: Any) -> int:
    if isinstance(raw, bool):
        raise CellError(_TYPE_ERRORS[TableColumnType.INTEGER])
    if isinstance(raw, str):
        # «1.234» en un entero es separador de miles (en un número sería ambiguo).
        text = raw.replace(".", "") if _THOUSANDS.match(raw) else _number_text(raw)
        raw = decimal.Decimal(text)
    if isinstance(raw, float | decimal.Decimal) and raw != int(raw):
        raise CellError(_TYPE_ERRORS[TableColumnType.INTEGER])
    return int(raw)


def _number(raw: Any) -> int | float:
    if isinstance(raw, bool):
        raise CellError(_TYPE_ERRORS[TableColumnType.NUMBER])
    value = float(_number_text(raw)) if isinstance(raw, str) else float(raw)
    if not math.isfinite(value):
        raise CellError(_TYPE_ERRORS[TableColumnType.NUMBER])
    return int(value) if value.is_integer() and abs(value) < 2**53 else value


def _boolean(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise CellError(_TYPE_ERRORS[TableColumnType.BOOLEAN])


def _date(raw: Any) -> str:
    if isinstance(raw, dt.datetime):
        return raw.date().isoformat()
    if isinstance(raw, dt.date):
        return raw.isoformat()
    text = str(raw)
    if len(text) > len("AAAA-MM-DD") or _DMY.match(text):
        return _parse_datetime(text).date().isoformat()
    return dt.date.fromisoformat(text).isoformat()


def _datetime(raw: Any) -> str:
    if isinstance(raw, dt.datetime):
        return _naive(raw).isoformat()
    if isinstance(raw, dt.date):
        return dt.datetime.combine(raw, dt.time()).isoformat()
    return _parse_datetime(str(raw)).isoformat()


_TYPE_ERRORS = {
    TableColumnType.STRING: "no es un texto",
    TableColumnType.INTEGER: "no es un número entero",
    TableColumnType.NUMBER: "no es un número",
    TableColumnType.BOOLEAN: "no es sí/no",
    TableColumnType.DATE: "no es una fecha (AAAA-MM-DD o DD/MM/AAAA)",
    TableColumnType.DATETIME: "no es una fecha y hora",
}

_CONVERTERS = {
    TableColumnType.STRING: _string,
    TableColumnType.INTEGER: _integer,
    TableColumnType.NUMBER: _number,
    TableColumnType.BOOLEAN: _boolean,
    TableColumnType.DATE: _date,
    TableColumnType.DATETIME: _datetime,
}


def coerce(column_type: TableColumnType, raw: Any) -> Any:
    """Valor JSON para la columna (``None`` si está vacío) o ``CellError``."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, str):
        raw = raw.strip()
    try:
        return _CONVERTERS[column_type](raw)
    except CellError:
        raise
    except (ValueError, TypeError, ArithmeticError, OverflowError) as exc:
        raise CellError(_TYPE_ERRORS[column_type]) from exc


def _to_text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # Excel guarda los códigos numéricos como 1.0
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    return str(value)


class RowError(ValueError):
    """Fila no válida: mensajes por columna."""

    def __init__(self, messages: list[str]) -> None:
        self.messages = messages
        super().__init__("; ".join(messages))


def validate_row(definition: TableDefinition, raw: Mapping[str, Any]) -> dict[str, Any]:
    """Fila con todas las columnas, convertidas, o ``RowError`` con todos los problemas."""
    messages: list[str] = []
    known = {c.name.lower(): c for c in definition.columns}
    unknown = [k for k in raw if k.lower() not in known]
    if unknown:
        messages.append(f"columnas desconocidas: {', '.join(unknown)}")
    given = {k.lower(): v for k, v in raw.items()}
    data: dict[str, Any] = {}
    for column in definition.columns:
        try:
            value = coerce(column.type, given.get(column.name.lower()))
        except CellError as exc:
            messages.append(f"{column.name}: {exc}")
            continue
        if value is None and column.required:
            messages.append(f"{column.name}: es obligatoria")
        data[column.name] = value
    if messages:
        raise RowError(messages)
    return data


def row_key(definition: TableDefinition, data: Mapping[str, Any]) -> str:
    key = json.dumps(
        [data[k] for k in definition.key_columns], ensure_ascii=False, separators=(",", ":")
    )
    if len(key) > MAX_ROW_KEY:
        raise RowError([f"la clave ocupa más de {MAX_ROW_KEY} caracteres"])
    return key


def arrow_value(column_type: TableColumnType, value: Any) -> Any:
    """Valor JSON guardado → valor para Arrow."""
    if value is None:
        return None
    if column_type == TableColumnType.DATE:
        return dt.date.fromisoformat(value)
    if column_type == TableColumnType.DATETIME:
        return dt.datetime.fromisoformat(value)
    if column_type == TableColumnType.NUMBER:
        return float(value)
    return value
