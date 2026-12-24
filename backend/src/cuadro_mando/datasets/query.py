"""Consultas sobre datasets con DuckDB: filtros, agrupación, agregaciones, orden y paginación.

El SQL se **construye** a partir de una especificación (``DatasetQuery``), nunca se acepta del
cliente: los nombres de columna se comprueban contra el esquema del dataset y se citan, y todos los
valores van como parámetros enlazados (``$1``…), convertidos con ``CAST`` al tipo de la columna.

Punto de extensión para la seguridad de datos (M3): ``mandatory_filters`` son filtros que el
servidor añade siempre (reglas de fila) y que el cliente no puede quitar, y ``allowed_group_by``
limita las columnas por las que se puede agrupar.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Any, Protocol, Self

import duckdb
import pyarrow as pa
import pyarrow.dataset as pads
from pydantic import BaseModel, Field, model_validator

from cuadro_mando.config import DatasetsSettings
from cuadro_mando.queries.params import ColumnType
from cuadro_mando.queries.service import column_type, json_value

MAX_VALUES = 1000
ColumnName = Annotated[str, Field(min_length=1, max_length=128)]


class FilterOp(StrEnum):
    EQ = "eq"
    NE = "ne"
    LT = "lt"
    LE = "le"
    GT = "gt"
    GE = "ge"
    IN = "in"
    NOT_IN = "not_in"
    BETWEEN = "between"
    CONTAINS = "contains"
    STARTS_WITH = "starts_with"
    IS_NULL = "is_null"
    NOT_NULL = "not_null"


_COMPARISON = {
    FilterOp.EQ: "=",
    FilterOp.NE: "<>",
    FilterOp.LT: "<",
    FilterOp.LE: "<=",
    FilterOp.GT: ">",
    FilterOp.GE: ">=",
}
_TEXT_OPS = {FilterOp.CONTAINS, FilterOp.STARTS_WITH}


class Filter(BaseModel):
    column: ColumnName
    op: FilterOp = FilterOp.EQ
    value: Any = None
    values: Annotated[list[Any], Field(max_length=MAX_VALUES)] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.op in {FilterOp.IN, FilterOp.NOT_IN} and not self.values:
            raise ValueError(f"El filtro {self.op} necesita «values»")
        if self.op == FilterOp.BETWEEN and (self.values is None or len(self.values) != 2):  # noqa: PLR2004
            raise ValueError("El filtro between necesita dos valores en «values»")
        if self.op in {*_COMPARISON, *_TEXT_OPS} and self.value is None:
            raise ValueError(f"El filtro {self.op} necesita «value»")
        return self


class AggregateFunc(StrEnum):
    COUNT = "count"
    COUNT_DISTINCT = "count_distinct"
    SUM = "sum"
    AVG = "avg"
    MIN = "min"
    MAX = "max"


_NUMERIC_ONLY = {AggregateFunc.SUM, AggregateFunc.AVG}
_NUMERIC = {ColumnType.INTEGER, ColumnType.NUMBER, ColumnType.DECIMAL}


class Aggregate(BaseModel):
    func: AggregateFunc
    column: ColumnName | None = Field(default=None, description="Sin columna: count(*).")
    alias: Annotated[str, Field(min_length=1, max_length=128)] | None = None

    @property
    def name(self) -> str:
        if self.alias:
            return self.alias
        return f"{self.func}_{self.column}" if self.column else str(self.func)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.column is None and self.func != AggregateFunc.COUNT:
            raise ValueError(f"La agregación {self.func} necesita columna")
        return self


class Order(BaseModel):
    column: ColumnName
    desc: bool = False


class DatasetQuery(BaseModel):
    columns: Annotated[list[ColumnName], Field(max_length=500)] | None = Field(
        default=None, description="Columnas a devolver (sin agrupar). Por defecto, todas."
    )
    filters: Annotated[list[Filter], Field(max_length=100)] = []
    group_by: Annotated[list[ColumnName], Field(max_length=20)] = []
    aggregates: Annotated[list[Aggregate], Field(max_length=50)] = []
    order_by: Annotated[list[Order], Field(max_length=20)] = []
    limit: Annotated[int, Field(ge=1)] = 1000
    offset: Annotated[int, Field(ge=0)] = 0
    with_total: bool = Field(default=False, description="Contar también el total de filas.")


class DatasetQueryError(ValueError):
    """La especificación no encaja con el esquema del dataset (columna desconocida, tipo…)."""


class DataPolicyError(DatasetQueryError):
    """La consulta no respeta la seguridad de datos del usuario (p. ej. pide detalle)."""


@dataclass(frozen=True, slots=True)
class DataPolicy:
    """Restricciones que impone el servidor (seguridad de datos, M3)."""

    mandatory_filters: Sequence[Filter] = ()
    allowed_group_by: frozenset[str] | None = None
    """Columnas por las que se puede agrupar; ``None``: todas."""
    row_filter: Sequence[Sequence[Filter]] | None = None
    """Seguridad de fila en forma normal disyuntiva: se ven las filas que cumplen todos los
    filtros de **alguno** de los grupos. ``None``: sin seguridad de fila; vacío: ninguna fila."""
    require_aggregation: bool = False
    """Solo datos agregados: agrupando y filtrando por ``allowed_group_by``."""
    min_group_size: int | None = None
    """Grupos con menos filas se omiten (``HAVING count(*) >= n``)."""

    def to_json(self) -> dict[str, Any]:
        return {
            "mandatory_filters": [f.model_dump(mode="json") for f in self.mandatory_filters],
            "allowed_group_by": sorted(self.allowed_group_by)
            if self.allowed_group_by is not None
            else None,
            "row_filter": [[f.model_dump(mode="json") for f in g] for g in self.row_filter]
            if self.row_filter is not None
            else None,
            "require_aggregation": self.require_aggregation,
            "min_group_size": self.min_group_size,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> DataPolicy:
        if not data:
            return cls()
        allowed = data.get("allowed_group_by")
        rows = data.get("row_filter")
        return cls(
            mandatory_filters=tuple(
                Filter.model_validate(f) for f in data.get("mandatory_filters", [])
            ),
            allowed_group_by=frozenset(allowed) if allowed is not None else None,
            row_filter=[[Filter.model_validate(f) for f in g] for g in rows]
            if rows is not None
            else None,
            require_aggregation=bool(data.get("require_aggregation")),
            min_group_size=data.get("min_group_size"),
        )


@dataclass
class BuiltQuery:
    sql: str
    params: list[Any] = field(default_factory=list)
    count_sql: str | None = None
    count_params: list[Any] = field(default_factory=list)


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


_DUCKDB_TYPES = {
    ColumnType.STRING: "VARCHAR",
    ColumnType.INTEGER: "BIGINT",
    ColumnType.NUMBER: "DOUBLE",
    ColumnType.DECIMAL: "DOUBLE",
    ColumnType.BOOLEAN: "BOOLEAN",
    ColumnType.DATE: "DATE",
    ColumnType.TIME: "TIME",
    ColumnType.DURATION: "INTERVAL",
}


def _cast_type(arrow_type: pa.DataType) -> str:
    logical = column_type(arrow_type)
    if logical == ColumnType.DATETIME:
        return "TIMESTAMPTZ" if getattr(arrow_type, "tz", None) else "TIMESTAMP"
    if logical == ColumnType.DECIMAL:
        return f"DECIMAL({min(arrow_type.precision, 38)}, {arrow_type.scale})"
    return _DUCKDB_TYPES.get(logical, "VARCHAR")


class _Builder:
    def __init__(self, schema: pa.Schema, params: list[Any] | None = None) -> None:
        self.types = {f.name: f.type for f in schema}
        self.params: list[Any] = [] if params is None else params
        """Valores enlazados ($1, $2…); se comparte entre constructores de la misma sentencia."""

    def column(self, name: str) -> str:
        if name not in self.types:
            raise DatasetQueryError(f"La columna «{name}» no existe en el dataset")
        return quote(name)

    def param(self, column: str, value: Any) -> str:
        self.params.append(value)
        return f"CAST(${len(self.params)} AS {_cast_type(self.types[column])})"

    def condition(self, f: Filter) -> str:  # noqa: PLR0911 (un caso por operador)
        col = self.column(f.column)
        if f.op == FilterOp.IS_NULL:
            return f"{col} IS NULL"
        if f.op == FilterOp.NOT_NULL:
            return f"{col} IS NOT NULL"
        if f.op in _COMPARISON:
            return f"{col} {_COMPARISON[f.op]} {self.param(f.column, f.value)}"
        if f.op in {FilterOp.IN, FilterOp.NOT_IN}:
            items = ", ".join(self.param(f.column, v) for v in f.values or [])
            negate = "NOT " if f.op == FilterOp.NOT_IN else ""
            return f"{col} {negate}IN ({items})"
        if f.op == FilterOp.BETWEEN:
            low, high = f.values or [None, None]
            return f"{col} BETWEEN {self.param(f.column, low)} AND {self.param(f.column, high)}"
        # contains / starts_with: sobre el texto, sin comodines (los % del valor son literales).
        self.params.append(str(f.value))
        placeholder = f"${len(self.params)}"
        if f.op == FilterOp.CONTAINS:
            return f"contains(lower(CAST({col} AS VARCHAR)), lower({placeholder}))"
        return f"starts_with(CAST({col} AS VARCHAR), {placeholder})"

    def aggregate(self, a: Aggregate) -> str:
        if a.column is None:
            expr = "count(*)"
        else:
            col = self.column(a.column)
            if a.func in _NUMERIC_ONLY and column_type(self.types[a.column]) not in _NUMERIC:
                raise DatasetQueryError(f"No se puede usar {a.func} con la columna «{a.column}»")
            expr = (
                f"count(DISTINCT {col})"
                if a.func == AggregateFunc.COUNT_DISTINCT
                else f"{a.func}({col})"
            )
        return f"{expr} AS {quote(a.name)}"


def row_filter_sql(b: _Builder, row_filter: Sequence[Sequence[Filter]] | None) -> str | None:
    """Condición de la seguridad de fila (``None`` sin seguridad; ``FALSE`` si no ve nada)."""
    if row_filter is None:
        return None
    groups = [" AND ".join(f"({b.condition(f)})" for f in g) or "TRUE" for g in row_filter]
    return " OR ".join(f"({g})" for g in groups) if groups else "FALSE"


class Source(Protocol):
    """Origen que no es un único snapshot (p. ej. un dataset combinado)."""

    schema: pa.Schema

    def register(self, con: duckdb.DuckDBPyConnection) -> None: ...

    def from_sql(self, params: list[Any]) -> str: ...


type AnySource = pads.Dataset | Source


def build(
    spec: DatasetQuery,
    schema: pa.Schema,
    *,
    max_rows: int,
    policy: DataPolicy | None = None,
    source: Source | None = None,
) -> BuiltQuery:
    """SQL de DuckDB sobre la tabla ``src`` (el dataset), o sobre ``source``, para ``spec``."""
    policy = policy or DataPolicy()
    params: list[Any] = []
    from_sql = source.from_sql(params) if source is not None else "src"
    b = _Builder(schema, params)
    grouped = bool(spec.group_by or spec.aggregates)
    if policy.allowed_group_by is not None:
        denied = [c for c in spec.group_by if c not in policy.allowed_group_by]
        if denied:
            raise DataPolicyError(f"No se permite agrupar por: {', '.join(denied)}")
    if policy.require_aggregation:
        allowed = ", ".join(sorted(policy.allowed_group_by or ())) or "ninguna columna"
        if not grouped:
            raise DataPolicyError(f"Solo puedes consultar datos agregados (por: {allowed})")
        filtered = [f.column for f in spec.filters]
        if denied := sorted(set(filtered) - set(policy.allowed_group_by or ())):
            raise DataPolicyError(f"No se permite filtrar por: {', '.join(denied)}")
    if grouped:
        select = [b.column(c) for c in spec.group_by] + [b.aggregate(a) for a in spec.aggregates]
        outputs = [*spec.group_by, *(a.name for a in spec.aggregates)]
    else:
        names = spec.columns or list(b.types)
        select = [b.column(c) for c in names]
        outputs = names
    if len(set(outputs)) != len(outputs):
        raise DatasetQueryError("Hay columnas de salida repetidas: usa «alias»")
    conditions = [b.condition(f) for f in [*policy.mandatory_filters, *spec.filters]]
    if (rows := row_filter_sql(b, policy.row_filter)) is not None:
        conditions.insert(0, rows)
    where = f" WHERE {' AND '.join(f'({c})' for c in conditions)}" if conditions else ""
    group = f" GROUP BY {', '.join(b.column(c) for c in spec.group_by)}" if spec.group_by else ""
    having = (
        f" HAVING count(*) >= {int(policy.min_group_size)}"
        if policy.min_group_size and grouped
        else ""
    )
    base = f"SELECT {', '.join(select)} FROM {from_sql}{where}{group}{having}"
    for o in spec.order_by:
        if o.column not in outputs:
            raise DatasetQueryError(
                f"Solo se puede ordenar por columnas del resultado: «{o.column}»"
            )
    # Orden estable para paginar: las columnas pedidas y, después, todas las del resultado.
    order_cols = [f"{quote(o.column)} {'DESC' if o.desc else 'ASC'}" for o in spec.order_by]
    order_cols += [f"{quote(c)} ASC" for c in outputs if c not in {o.column for o in spec.order_by}]
    order = f" ORDER BY {', '.join(order_cols)}" if order_cols else ""
    limit = min(spec.limit, max_rows)
    params = list(b.params)
    sql = f"SELECT * FROM ({base}) AS q{order} LIMIT {limit} OFFSET {spec.offset}"
    built = BuiltQuery(sql, params)
    if spec.with_total:
        built.count_sql = f"SELECT count(*) FROM ({base}) AS q"
        built.count_params = list(params)
    return built


@dataclass(frozen=True, slots=True)
class DatasetResult:
    columns: list[tuple[str, ColumnType]]
    rows: list[list[Any]]
    total: int | None
    limit: int
    offset: int


def _connect(settings: DatasetsSettings) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(
        config={
            # El SQL lo construye el servidor, pero por si acaso: sin acceso a ficheros ni red.
            "enable_external_access": False,
            "memory_limit": settings.duckdb_memory_limit,
            "threads": settings.duckdb_threads,
            "temp_directory": tempfile.gettempdir() + "/cuadro-mando-duckdb",
        }
    )


def _register(con: duckdb.DuckDBPyConnection, source: AnySource) -> None:
    if isinstance(source, pads.Dataset):
        con.register("src", source)
    else:
        source.register(con)


def _combined(source: AnySource) -> Source | None:
    return None if isinstance(source, pads.Dataset) else source


def run(
    source: AnySource,
    spec: DatasetQuery,
    settings: DatasetsSettings,
    policy: DataPolicy | None = None,
) -> DatasetResult:
    """Ejecuta ``spec`` sobre un dataset de Arrow (p. ej. un snapshot Parquet) o un origen
    combinado."""
    built = build(
        spec,
        source.schema,
        max_rows=settings.query_max_rows,
        policy=policy,
        source=_combined(source),
    )
    con = _connect(settings)
    try:
        _register(con, source)
        try:
            table = con.sql(built.sql, params=built.params).to_arrow_table()
            total = None
            if built.count_sql is not None:
                row = con.execute(built.count_sql, built.count_params).fetchone()
                total = int(row[0]) if row else 0
        except duckdb.ConversionException as exc:
            raise DatasetQueryError(f"Valor no válido para la columna: {exc}") from exc
        except (duckdb.InvalidInputException, duckdb.BinderException) as exc:
            raise DatasetQueryError(str(exc).splitlines()[0]) from exc
    finally:
        con.close()
    cells = [[json_value(v) for v in col.to_pylist()] for col in table.columns]
    return DatasetResult(
        columns=[(f.name, column_type(f.type)) for f in table.schema],
        rows=[list(r) for r in zip(*cells, strict=True)],
        total=total,
        limit=min(spec.limit, settings.query_max_rows),
        offset=spec.offset,
    )


class DatasetStream:
    """Resultado de una consulta sobre un dataset leído por lotes de Arrow (para exportar).

    Mantiene abierta la conexión de DuckDB hasta agotar ``batches()`` o llamar a ``close()``.
    """

    def __init__(self, con: duckdb.DuckDBPyConnection, reader: pa.RecordBatchReader) -> None:
        self._con = con
        self._reader = reader
        self.schema: pa.Schema = reader.schema

    def batches(self) -> Iterator[pa.RecordBatch]:
        try:
            yield from self._reader
        finally:
            self.close()

    def close(self) -> None:
        self._con.close()


def _export_spec(spec: DatasetQuery, max_rows: int, offset: int = 0) -> DatasetQuery:
    return spec.model_copy(update={"limit": max_rows, "offset": offset, "with_total": False})


def count(
    source: AnySource,
    spec: DatasetQuery,
    settings: DatasetsSettings,
    policy: DataPolicy | None = None,
) -> int:
    """Filas que devolvería ``spec`` sin paginar."""
    built = build(
        spec.model_copy(update={"with_total": True}),
        source.schema,
        max_rows=1,
        policy=policy,
        source=_combined(source),
    )
    assert built.count_sql is not None  # noqa: S101
    con = _connect(settings)
    try:
        _register(con, source)
        row = _execute(con, built.count_sql, built.count_params).fetchone()
    finally:
        con.close()
    return int(row[0]) if row else 0


def open_stream(
    source: AnySource,
    spec: DatasetQuery,
    settings: DatasetsSettings,
    *,
    max_rows: int,
    policy: DataPolicy | None = None,
    batch_rows: int = 10_000,
    offset: int = 0,
) -> DatasetStream:
    """Ejecuta ``spec`` (hasta ``max_rows`` filas desde ``offset``) y devuelve el lector por
    lotes.

    Los errores de la especificación (``DatasetQueryError``) saltan aquí, antes de leer nada.
    """
    built = build(
        _export_spec(spec, max_rows, offset),
        source.schema,
        max_rows=max_rows,
        policy=policy,
        source=_combined(source),
    )
    con = _connect(settings)
    try:
        _register(con, source)
        try:
            reader = con.sql(built.sql, params=built.params).to_arrow_reader(batch_rows)
        except duckdb.ConversionException as exc:
            raise DatasetQueryError(f"Valor no válido para la columna: {exc}") from exc
        except (duckdb.InvalidInputException, duckdb.BinderException) as exc:
            raise DatasetQueryError(str(exc).splitlines()[0]) from exc
    except BaseException:
        con.close()
        raise
    return DatasetStream(con, reader)


def _execute(
    con: duckdb.DuckDBPyConnection, sql: str, params: list[Any]
) -> duckdb.DuckDBPyConnection:
    try:
        return con.execute(sql, params)
    except duckdb.ConversionException as exc:
        raise DatasetQueryError(f"Valor no válido para la columna: {exc}") from exc
    except (duckdb.InvalidInputException, duckdb.BinderException) as exc:
        raise DatasetQueryError(str(exc).splitlines()[0]) from exc
