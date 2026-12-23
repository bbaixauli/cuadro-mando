"""Ejecución de consultas con lectura por lotes (streaming) a Arrow.

Los resultados nunca se cargan enteros en memoria: se leen ``batch_size`` filas cada vez y se
convierten en ``pyarrow.RecordBatch`` con el esquema homogéneo de ``types``. El límite de filas
corta la lectura y marca el resultado como truncado.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

from cuadro_mando.connectors import DbApiConnection
from cuadro_mando.connectors.types import (
    Column,
    columns_from_description,
    infer_type,
    oracle_output_type_handler,
    to_array,
)
from cuadro_mando.db.models import ServerEngine


@dataclass(frozen=True, slots=True)
class QueryLimits:
    max_rows: int | None = None
    """Filas como máximo; ``None`` sin límite."""
    batch_size: int = 10_000
    timeout_seconds: int | None = None
    """Tiempo máximo de esta consulta; ``None``: el de la conexión."""


def _set_timeout(conn: Any, engine: ServerEngine, seconds: int) -> Callable[[], None]:
    """Fija el tiempo máximo de la siguiente consulta y devuelve cómo restaurar el anterior.

    Hay que restaurarlo porque la conexión vuelve al pool (en autocommit, el ``SET`` dura toda la
    sesión).
    """
    ms = int(seconds * 1000)
    if engine == ServerEngine.ORACLE:
        previous = conn.call_timeout

        def restore_oracle() -> None:
            conn.call_timeout = previous

        conn.call_timeout = ms
        return restore_oracle
    if engine == ServerEngine.POSTGRESQL:
        variable, value = "statement_timeout", ms
    elif "mariadb" in conn.get_server_info().lower():
        variable, value = "SESSION max_statement_time", seconds
    else:
        variable, value = "SESSION max_execution_time", ms
    _run(conn, f"SET {variable} = {value}")
    return lambda: _run(conn, f"SET {variable} = DEFAULT")


def _run(conn: Any, statement: str) -> None:
    cursor = conn.cursor()
    try:
        cursor.execute(statement)
    finally:
        cursor.close()


@dataclass
class QueryStream:
    """Resultado de una consulta en curso. Se recorre una vez con ``batches()``."""

    engine: ServerEngine
    cursor: Any
    limits: QueryLimits
    columns: list[Column]
    rows: int = 0
    truncated: bool = False
    _types: list[pa.DataType | None] = field(default_factory=list)
    _on_close: list[Callable[[], None]] = field(default_factory=list)
    _closed: bool = False

    @property
    def schema(self) -> pa.Schema | None:
        """Esquema Arrow; ``None`` mientras haya columnas cuyo tipo depende de los datos."""
        if any(t is None for t in self._types):
            return None
        return pa.schema(
            [pa.field(c.name, t) for c, t in zip(self.columns, self._types, strict=True)]
        )

    def _fetch(self, size: int) -> list[Any]:
        rows: list[Any] = self.cursor.fetchmany(size)
        return rows

    def batches(self) -> Iterator[pa.RecordBatch]:
        limit = self.limits.max_rows
        try:
            while True:
                size = self.limits.batch_size
                if limit is not None:
                    # Una fila de más para saber si el resultado se ha cortado.
                    size = min(size, limit - self.rows + 1)
                rows = self._fetch(size)
                if not rows:
                    break
                if limit is not None and self.rows + len(rows) > limit:
                    rows = rows[: limit - self.rows]
                    self.truncated = True
                if rows:
                    yield self._to_batch(rows)
                    self.rows += len(rows)
                if self.truncated:
                    break
        finally:
            self.close()

    def _to_batch(self, rows: list[Any]) -> pa.RecordBatch:
        values = list(zip(*rows, strict=True)) if rows else [()] * len(self.columns)
        for i, t in enumerate(self._types):
            if t is None:
                self._types[i] = infer_type(values[i])
        arrays = [to_array(list(v), t) for v, t in zip(values, self._types, strict=True)]
        schema = self.schema
        assert schema is not None  # noqa: S101 (todos los tipos quedan resueltos arriba)
        return pa.RecordBatch.from_arrays(arrays, schema=schema)

    def table(self) -> pa.Table:
        """Lee todo el resultado (respetando el límite) en una tabla."""
        batches = list(self.batches())
        if batches:
            return pa.Table.from_batches(batches)
        schema = self.schema or pa.schema(
            [
                pa.field(c.name, t or pa.string())
                for c, t in zip(self.columns, self._types, strict=True)
            ]
        )
        return schema.empty_table()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for action in (self.cursor.close, *reversed(self._on_close)):
            with contextlib.suppress(Exception):  # la conexión puede estar ya rota
                action()


def _columns(engine: ServerEngine, cursor: Any) -> list[Column]:
    if cursor.description is None:
        raise ValueError("La sentencia no devuelve filas")
    return columns_from_description(engine, cursor.description)


def execute(
    conn: DbApiConnection,
    engine: ServerEngine,
    sql: str,
    params: Mapping[str, Any] | None = None,
    limits: QueryLimits | None = None,
) -> QueryStream:
    """Ejecuta ``sql`` (con parámetros enlazados en el estilo del driver) y devuelve el flujo."""
    limits = limits or QueryLimits()
    on_close: list[Callable[[], None]] = []
    if limits.timeout_seconds is not None:
        on_close.append(_set_timeout(conn, engine, limits.timeout_seconds))
    if engine == ServerEngine.POSTGRESQL:
        # Cursor de servidor (necesita una transacción): el resultado se lee por lotes sin
        # traerlo entero al cliente.
        transaction = conn.transaction()  # type: ignore[attr-defined]
        transaction.__enter__()
        on_close.append(lambda: transaction.__exit__(None, None, None))
        cursor = conn.cursor(name="cm_query")  # type: ignore[call-arg]
        cursor.itersize = limits.batch_size
    elif engine == ServerEngine.MYSQL:
        import pymysql.cursors  # noqa: PLC0415

        cursor = conn.cursor(pymysql.cursors.SSCursor)  # type: ignore[call-arg]
    else:
        cursor = conn.cursor()
        cursor.arraysize = min(limits.batch_size, 10_000)
        cursor.prefetchrows = cursor.arraysize + 1
        cursor.outputtypehandler = oracle_output_type_handler
    try:
        cursor.execute(sql, params or {})
        columns = _columns(engine, cursor)
    except BaseException:
        QueryStream(engine, cursor, limits, [], _on_close=on_close).close()
        raise
    return QueryStream(
        engine=engine,
        cursor=cursor,
        limits=limits,
        columns=columns,
        _types=[c.arrow_type for c in columns],
        _on_close=on_close,
    )
