"""Mapeo homogéneo de los tipos de cada motor a Arrow.

Reglas comunes a los tres motores:

- Enteros → ``int64``; reales → ``float64``; decimales con precisión y escala → ``decimal128``
  (``decimal256`` si la precisión pasa de 38). Los números sin precisión (``NUMBER`` de Oracle,
  ``numeric`` de PostgreSQL) → ``float64``; los ``NUMBER(p, 0)`` de Oracle con p ≤ 18 → ``int64``.
- Fechas → ``date32``; fecha y hora → ``timestamp[us]`` (con zona: UTC); hora → ``time64[us]``
  (MySQL ``TIME`` es una duración → ``duration[us]``); intervalos día-segundo → ``duration[us]``.
- Texto (incluidos CLOB, JSON, UUID…) → ``string``; binarios (BLOB, RAW, bytea) → ``binary``.
- Tipos sin equivalente claro → ``string`` con su representación textual.
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import oracledb
import psycopg
import pyarrow as pa
from pymysql.constants import FIELD_TYPE

from cuadro_mando.db.models import ServerEngine

MAX_DECIMAL128 = 38
MAX_DECIMAL256 = 76
MAX_INT64_DIGITS = 18
ORACLE_FLOAT_SCALE = -127
"""Escala que informa Oracle para ``NUMBER`` sin precisión y ``FLOAT``."""

# Contexto amplio: el de por defecto (28 dígitos) no basta para DECIMAL(38) o mayores.
_DECIMAL_CONTEXT = decimal.Context(prec=MAX_DECIMAL256 + 4)

TIMESTAMP = pa.timestamp("us")
TIMESTAMP_TZ = pa.timestamp("us", tz="UTC")


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    source_type: str
    """Tipo en la BBDD de origen, para mostrarlo (``int4``, ``NUMBER(10,2)``, ``VARCHAR``…)."""
    arrow_type: pa.DataType | None
    """``None``: se decide con los primeros valores (texto o binario en MySQL)."""


def _decimal(precision: int, scale: int) -> pa.DataType:
    if scale < 0 or precision <= 0:
        return pa.float64()
    if precision <= MAX_DECIMAL128:
        return pa.decimal128(precision, scale)
    if precision <= MAX_DECIMAL256:
        return pa.decimal256(precision, scale)
    return pa.float64()


# --- PostgreSQL --------------------------------------------------------------------------------

_PG_TYPES: dict[str, pa.DataType] = {
    "bool": pa.bool_(),
    "int2": pa.int64(),
    "int4": pa.int64(),
    "int8": pa.int64(),
    "oid": pa.int64(),
    "float4": pa.float64(),
    "float8": pa.float64(),
    "money": pa.string(),
    "date": pa.date32(),
    "timestamp": TIMESTAMP,
    "timestamptz": TIMESTAMP_TZ,
    "time": pa.time64("us"),
    "interval": pa.duration("us"),
    "bytea": pa.binary(),
}


def _pg_columns(description: Sequence[Any]) -> list[Column]:
    columns = []
    for col in description:
        info = psycopg.postgres.types.get(col.type_code)
        name = info.name if info else str(col.type_code)
        if name == "numeric":
            precision, scale = col.precision, col.scale
            arrow = _decimal(precision, scale) if precision else pa.float64()
            source = f"numeric({precision},{scale})" if precision else "numeric"
        else:
            arrow = _PG_TYPES.get(name, pa.string())
            source = name
        columns.append(Column(col.name, source, arrow))
    return columns


# --- Oracle ------------------------------------------------------------------------------------

_ORACLE_TYPES: dict[Any, pa.DataType] = {
    oracledb.DB_TYPE_BINARY_FLOAT: pa.float64(),
    oracledb.DB_TYPE_BINARY_DOUBLE: pa.float64(),
    oracledb.DB_TYPE_BINARY_INTEGER: pa.int64(),
    oracledb.DB_TYPE_DATE: TIMESTAMP,  # DATE de Oracle incluye la hora
    oracledb.DB_TYPE_TIMESTAMP: TIMESTAMP,
    oracledb.DB_TYPE_TIMESTAMP_LTZ: TIMESTAMP,
    oracledb.DB_TYPE_TIMESTAMP_TZ: TIMESTAMP_TZ,
    oracledb.DB_TYPE_RAW: pa.binary(),
    oracledb.DB_TYPE_LONG_RAW: pa.binary(),
    oracledb.DB_TYPE_BLOB: pa.binary(),
    oracledb.DB_TYPE_BOOLEAN: pa.bool_(),
    oracledb.DB_TYPE_INTERVAL_DS: pa.duration("us"),
}


def oracle_number_type(precision: int, scale: int) -> pa.DataType:
    if precision == 0 or scale == ORACLE_FLOAT_SCALE:
        return pa.float64()
    if scale == 0:
        return pa.int64() if precision <= MAX_INT64_DIGITS else _decimal(precision, 0)
    return _decimal(precision, scale)


def _oracle_columns(description: Sequence[Any]) -> list[Column]:
    columns = []
    for name, type_code, _display, _size, precision, scale, _null in description:
        if type_code is oracledb.DB_TYPE_NUMBER:
            arrow = oracle_number_type(
                precision or 0, scale if scale is not None else ORACLE_FLOAT_SCALE
            )
            source = f"NUMBER({precision},{scale})" if precision else "NUMBER"
        else:
            arrow = _ORACLE_TYPES.get(type_code, pa.string())
            source = type_code.name if hasattr(type_code, "name") else str(type_code)
        columns.append(Column(name, source, arrow))
    return columns


def oracle_output_type_handler(cursor: Any, metadata: Any) -> Any:
    """LOB como texto o bytes (sin ida y vuelta por cada valor) y decimales como ``Decimal``."""
    if metadata.type_code is oracledb.DB_TYPE_CLOB:
        return cursor.var(oracledb.DB_TYPE_LONG, arraysize=cursor.arraysize)
    if metadata.type_code is oracledb.DB_TYPE_NCLOB:
        return cursor.var(oracledb.DB_TYPE_LONG_NVARCHAR, arraysize=cursor.arraysize)
    if metadata.type_code is oracledb.DB_TYPE_BLOB:
        return cursor.var(oracledb.DB_TYPE_LONG_RAW, arraysize=cursor.arraysize)
    if metadata.type_code is oracledb.DB_TYPE_NUMBER:
        arrow = oracle_number_type(metadata.precision or 0, metadata.scale or 0)
        if pa.types.is_decimal(arrow):
            return cursor.var(decimal.Decimal, arraysize=cursor.arraysize)
    return None


# --- MySQL / MariaDB ---------------------------------------------------------------------------

_MYSQL_TYPES: dict[int, pa.DataType] = {
    FIELD_TYPE.TINY: pa.int64(),
    FIELD_TYPE.SHORT: pa.int64(),
    FIELD_TYPE.LONG: pa.int64(),
    FIELD_TYPE.LONGLONG: pa.int64(),
    FIELD_TYPE.INT24: pa.int64(),
    FIELD_TYPE.YEAR: pa.int64(),
    FIELD_TYPE.FLOAT: pa.float64(),
    FIELD_TYPE.DOUBLE: pa.float64(),
    FIELD_TYPE.DATE: pa.date32(),
    FIELD_TYPE.NEWDATE: pa.date32(),
    FIELD_TYPE.DATETIME: TIMESTAMP,
    FIELD_TYPE.TIMESTAMP: TIMESTAMP,
    FIELD_TYPE.TIME: pa.duration("us"),
    FIELD_TYPE.BIT: pa.binary(),
    FIELD_TYPE.GEOMETRY: pa.binary(),
    FIELD_TYPE.JSON: pa.string(),
    FIELD_TYPE.ENUM: pa.string(),
    FIELD_TYPE.SET: pa.string(),
}
_MYSQL_NAMES = {v: k for k, v in vars(FIELD_TYPE).items() if isinstance(v, int)}


def _mysql_columns(description: Sequence[Any]) -> list[Column]:
    columns = []
    for name, type_code, _display, length, _precision, scale, _null in description:
        if type_code in {FIELD_TYPE.DECIMAL, FIELD_TYPE.NEWDECIMAL}:
            # La longitud incluye el signo y el punto decimal: la precisión real es algo menor.
            digits = max((length or 0) - (1 if scale else 0) - 1, (scale or 0) + 1)
            arrow = _decimal(digits, scale or 0)
            source = f"DECIMAL({digits},{scale})"
        else:
            # Cadenas y BLOB comparten códigos: texto o binario según el juego de caracteres.
            arrow = _MYSQL_TYPES.get(type_code)
            source = _MYSQL_NAMES.get(type_code, str(type_code))
        columns.append(Column(name, source, arrow))
    return columns


_COLUMNS: dict[ServerEngine, Callable[[Sequence[Any]], list[Column]]] = {
    ServerEngine.POSTGRESQL: _pg_columns,
    ServerEngine.ORACLE: _oracle_columns,
    ServerEngine.MYSQL: _mysql_columns,
}


def columns_from_description(engine: ServerEngine, description: Sequence[Any]) -> list[Column]:
    return _COLUMNS[engine](description)


# --- Conversión de valores ---------------------------------------------------------------------


def _to_text(value: Any) -> Any:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode("utf-8", errors="replace")
    if isinstance(value, decimal.Decimal):
        return format(value, "f")
    return str(value)


def _to_binary(value: Any) -> Any:
    if value is None or isinstance(value, bytes):
        return value
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, str):
        return value.encode()
    return str(value).encode()


def _to_utc(value: Any) -> Any:
    if isinstance(value, dt.datetime) and value.tzinfo is not None:
        return value.astimezone(dt.UTC).replace(tzinfo=None)
    return value


def infer_type(values: Sequence[Any]) -> pa.DataType:
    """Tipo de una columna sin tipo declarado según su primer valor no nulo."""
    for value in values:
        if value is None:
            continue
        if isinstance(value, (bytes, bytearray, memoryview)):
            return pa.binary()
        return pa.string()
    return pa.string()


def to_array(values: list[Any], arrow_type: pa.DataType) -> pa.Array:  # noqa: PLR0911
    if pa.types.is_string(arrow_type):
        return pa.array([_to_text(v) for v in values], type=arrow_type)
    if pa.types.is_binary(arrow_type):
        return pa.array([_to_binary(v) for v in values], type=arrow_type)
    if pa.types.is_timestamp(arrow_type) and arrow_type.tz is not None:
        return pa.array([_to_utc(v) for v in values], type=arrow_type)
    if pa.types.is_floating(arrow_type):
        return pa.array([None if v is None else float(v) for v in values], type=arrow_type)
    if pa.types.is_integer(arrow_type):
        return pa.array([None if v is None else int(v) for v in values], type=arrow_type)
    if pa.types.is_decimal(arrow_type):
        scale = decimal.Decimal(1).scaleb(-arrow_type.scale)
        return pa.array(
            [
                None if v is None else decimal.Decimal(v).quantize(scale, context=_DECIMAL_CONTEXT)
                for v in values
            ],
            type=arrow_type,
        )
    return pa.array(values, type=arrow_type)
