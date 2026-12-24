"""Ejecución de consultas guardadas o en edición: vista previa contra la fuente."""

from __future__ import annotations

import base64
import contextlib
import datetime as dt
import decimal
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from cuadro_mando.connections import RestPool
from cuadro_mando.connectors import DbApiConnection, rest
from cuadro_mando.connectors.pool import ConnectionPool
from cuadro_mando.connectors.query import QueryLimits, QueryStream, execute
from cuadro_mando.db.models import ServerEngine
from cuadro_mando.queries.params import ColumnType, ParameterDef, resolve_values
from cuadro_mando.queries.sql import bind


def column_type(arrow_type: pa.DataType) -> ColumnType:  # noqa: PLR0911 (un caso por familia)
    if pa.types.is_boolean(arrow_type):
        return ColumnType.BOOLEAN
    if pa.types.is_integer(arrow_type):
        return ColumnType.INTEGER
    if pa.types.is_floating(arrow_type):
        return ColumnType.NUMBER
    if pa.types.is_decimal(arrow_type):
        return ColumnType.DECIMAL
    if pa.types.is_date(arrow_type):
        return ColumnType.DATE
    if pa.types.is_timestamp(arrow_type):
        return ColumnType.DATETIME
    if pa.types.is_time(arrow_type):
        return ColumnType.TIME
    if pa.types.is_duration(arrow_type):
        return ColumnType.DURATION
    if pa.types.is_binary(arrow_type) or pa.types.is_large_binary(arrow_type):
        return ColumnType.BINARY
    return ColumnType.STRING


MAX_JSON_BINARY = 64


def json_value(value: Any) -> Any:  # noqa: PLR0911 (un caso por tipo)
    """Valor de una celda representable en JSON sin perder precisión."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, decimal.Decimal):
        return str(value)  # los decimales viajan como texto: JSON no tiene precisión arbitraria
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return value.total_seconds()
    if isinstance(value, bytes):
        encoded = base64.b64encode(value[:MAX_JSON_BINARY]).decode()
        return encoded + ("…" if len(value) > MAX_JSON_BINARY else "")
    return str(value)


@dataclass(frozen=True, slots=True)
class ResultColumn:
    name: str
    type: ColumnType
    source_type: str


@dataclass(frozen=True, slots=True)
class PreviewResult:
    columns: list[ResultColumn]
    rows: list[list[Any]]
    truncated: bool
    duration_ms: int


def _limit_mysql(conn: DbApiConnection, rows: int | None) -> None:
    """``sql_select_limit`` corta en el servidor: al cerrar un cursor sin búfer, PyMySQL lee el
    resto del resultado, que así no puede ser enorme."""
    cursor = conn.cursor()
    try:
        cursor.execute(f"SET SESSION sql_select_limit = {rows if rows else 'DEFAULT'}")
    finally:
        cursor.close()


def preview(  # noqa: PLR0917 (consulta, valores y límites)
    pool: ConnectionPool | RestPool,
    sql: str,
    parameters: Sequence[ParameterDef],
    values: Mapping[str, Any],
    max_rows: int,
    timeout_seconds: int,
) -> PreviewResult:
    """Ejecuta la consulta contra la fuente leyendo como mucho ``max_rows`` filas."""
    engine = pool.params.engine
    resolved = resolve_values(parameters, values, engine)
    limits = QueryLimits(
        max_rows=max_rows, batch_size=max_rows + 1, timeout_seconds=timeout_seconds
    )
    start = time.perf_counter()
    stream: QueryStream
    if isinstance(pool, RestPool):
        stream = rest.execute(pool.source, rest.parse_request(sql), resolved, limits)
        table = stream.table()
    else:
        bound = bind(sql, engine, resolved)
        with pool.connection() as conn:
            if engine == ServerEngine.MYSQL:
                _limit_mysql(conn, max_rows + 1)
            try:
                stream = execute(conn, engine, bound.sql, bound.params, limits)
                table = stream.table()
            finally:
                if engine == ServerEngine.MYSQL:
                    with contextlib.suppress(Exception):
                        _limit_mysql(conn, None)
    columns = [
        ResultColumn(c.name, column_type(f.type), c.source_type)
        for c, f in zip(stream.columns, table.schema, strict=True)
    ]
    # Por columnas: puede haber nombres repetidos (``SELECT a.id, b.id``).
    cells = [[json_value(v) for v in col.to_pylist()] for col in table.columns]
    rows = [list(row) for row in zip(*cells, strict=True)]
    return PreviewResult(
        columns=columns,
        rows=rows,
        truncated=stream.truncated,
        duration_ms=round((time.perf_counter() - start) * 1000),
    )
