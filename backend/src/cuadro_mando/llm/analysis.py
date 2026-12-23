"""Análisis de datos con el LLM: qué se le envía y con qué límites.

Solo se envían **agregados** y, si la seguridad del dataset lo permite, una **muestra acotada**;
siempre calculados con la seguridad del usuario (``DataPolicy``: filas visibles, agregación
obligatoria, grupos mínimos). Las columnas enmascaradas nunca salen. Con agregación obligatoria
tampoco se envían mínimos, máximos ni muestra: podrían revelar un valor individual.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import pyarrow.dataset as pads

from cuadro_mando.config import DatasetsSettings
from cuadro_mando.datasets.query import (
    Aggregate,
    AggregateFunc,
    DataPolicy,
    DatasetQuery,
    DatasetQueryError,
    Order,
    run,
)
from cuadro_mando.llm.client import Message
from cuadro_mando.queries.params import ColumnType

SAMPLE_ROWS = 20
TOP_VALUES = 10
TOP_COLUMNS = 12
MAX_COLUMNS = 60
MAX_CELL = 80
MAX_CONTEXT_CHARS = 30_000
MAX_COMPONENT_ROWS = 50
_AGGREGATES_PER_QUERY = 48

_NUMERIC = {ColumnType.INTEGER, ColumnType.NUMBER, ColumnType.DECIMAL}
_TEMPORAL = {ColumnType.DATE, ColumnType.DATETIME, ColumnType.TIME}
_CATEGORICAL = {ColumnType.STRING, ColumnType.BOOLEAN}

_SYSTEM = """\
Eres un analista de datos. Analizas datos de una aplicación de cuadros de mando y explicas en \
español, de forma clara y concisa, lo más relevante: magnitudes, distribución, concentración, \
tendencias, valores llamativos y posibles problemas de calidad de los datos.

- Te basas SOLO en los datos que se te dan: son agregados o una muestra, no el conjunto \
completo. Si algo no se puede concluir con ellos, dilo.
- No inventes cifras. Cita los números en los que te apoyas.
- Algunas columnas están enmascaradas: no especules sobre su contenido.
- Responde en Markdown con secciones breves (## Resumen, ## Hallazgos, ## Siguientes pasos) \
y viñetas. Como mucho unas 400 palabras."""


@dataclass(frozen=True, slots=True)
class ColumnInfo:
    name: str
    type: ColumnType
    label: str | None = None


@dataclass(slots=True)
class AnalysisContext:
    """Texto que se envía al LLM y lo que contiene (para la auditoría y la interfaz)."""

    text: str
    rows: int | None = None
    columns: list[str] = field(default_factory=list)
    masked: list[str] = field(default_factory=list)
    sample_rows: int = 0
    notes: list[str] = field(default_factory=list)
    truncated: bool = False

    def summary(self) -> dict[str, Any]:
        return {
            "rows": self.rows,
            "columns": len(self.columns),
            "masked": self.masked,
            "sample_rows": self.sample_rows,
            "truncated": self.truncated,
        }


def cell(value: Any) -> str:
    """Valor como texto corto para el contexto."""
    if value is None:
        return "∅"
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, Decimal):
        return f"{float(value):.6g}"
    if isinstance(value, dt.datetime | dt.date | dt.time):
        return value.isoformat()
    text = str(value).replace("\n", " ").replace("|", "/")
    return text if len(text) <= MAX_CELL else text[: MAX_CELL - 1] + "…"


def _name(column: ColumnInfo) -> str:
    return (
        f"{column.name} «{column.label}»"
        if column.label and column.label != column.name
        else column.name
    )


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines.extend("| " + " | ".join(cell(v) for v in row) + " |" for row in rows)
    return "\n".join(lines)


class _Runner:
    def __init__(
        self, source: pads.Dataset, settings: DatasetsSettings, policy: DataPolicy
    ) -> None:
        self.source = source
        self.settings = settings
        self.policy = policy
        self.notes: list[str] = []

    def __call__(self, spec: DatasetQuery, what: str) -> list[list[Any]] | None:
        try:
            return run(self.source, spec, self.settings, self.policy).rows
        except DatasetQueryError as exc:
            self.notes.append(f"Sin {what}: {exc}")
            return None


def _stats(
    runner: _Runner, columns: list[ColumnInfo], restricted: bool
) -> tuple[int | None, dict[str, dict[str, Any]]]:
    """Recuento de filas y estadísticas por columna (sin mín./máx. con agregación obligatoria)."""
    wanted: list[tuple[str, str, Aggregate]] = []
    for c in columns:
        funcs: list[AggregateFunc] = []
        if c.type in _NUMERIC:
            funcs = [AggregateFunc.SUM, AggregateFunc.AVG]
            if not restricted:
                funcs += [AggregateFunc.MIN, AggregateFunc.MAX]
        elif c.type in _TEMPORAL and not restricted:
            funcs = [AggregateFunc.MIN, AggregateFunc.MAX]
        if c.type in _CATEGORICAL or c.type in _TEMPORAL:
            funcs.append(AggregateFunc.COUNT_DISTINCT)
        for func in funcs:
            alias = f"a{len(wanted)}"
            wanted.append((c.name, str(func), Aggregate(func=func, column=c.name, alias=alias)))
    rows_total: int | None = None
    stats: dict[str, dict[str, Any]] = {}
    chunks = [
        wanted[i : i + _AGGREGATES_PER_QUERY] for i in range(0, len(wanted), _AGGREGATES_PER_QUERY)
    ]
    for index, chunk in enumerate(chunks or [[]]):
        aggregates = [Aggregate(func=AggregateFunc.COUNT, alias="n"), *(a for _, _, a in chunk)]
        result = runner(DatasetQuery(aggregates=aggregates, limit=1), "estadísticas")
        if not result:
            continue
        row = result[0]
        if index == 0:
            rows_total = int(row[0]) if row[0] is not None else 0
        for (column, func_name, _), value in zip(chunk, row[1:], strict=True):
            stats.setdefault(column, {})[func_name] = value
    return rows_total, stats


def _top_values(
    runner: _Runner, column: ColumnInfo, policy: DataPolicy, limit: int = TOP_VALUES
) -> list[list[Any]] | None:
    if policy.allowed_group_by is not None and column.name not in policy.allowed_group_by:
        return None
    return runner(
        DatasetQuery(
            group_by=[column.name],
            aggregates=[Aggregate(func=AggregateFunc.COUNT, alias="n")],
            order_by=[Order(column="n", desc=True)],
            limit=limit,
        ),
        f"valores frecuentes de {column.name}",
    )


def _describe_stats(column: ColumnInfo, stats: dict[str, Any]) -> str:
    labels = {
        "sum": "suma",
        "avg": "media",
        "min": "mín.",
        "max": "máx.",
        "count_distinct": "valores distintos",
    }
    parts = [f"{labels[k]} {cell(v)}" for k, v in stats.items() if k in labels]
    return f"- {_name(column)} ({column.type}): " + (", ".join(parts) or "sin estadísticas")


def dataset_context(  # noqa: PLR0917 (dataset, origen, política y máscara)
    name: str,
    columns: list[ColumnInfo],
    source: pads.Dataset,
    settings: DatasetsSettings,
    policy: DataPolicy,
    masked: set[str],
    *,
    sample_rows: int = SAMPLE_ROWS,
    max_chars: int = MAX_CONTEXT_CHARS,
) -> AnalysisContext:
    """Perfil del dataset tal como lo ve el usuario: recuento, estadísticas, valores frecuentes
    y, si se puede, una muestra. Sin las columnas enmascaradas."""
    runner = _Runner(source, settings, policy)
    restricted = policy.require_aggregation
    visible = [c for c in columns if c.name not in masked][:MAX_COLUMNS]
    hidden = [c.name for c in columns if c.name in masked]
    notes = []
    if len(columns) - len(hidden) > MAX_COLUMNS:
        notes.append(f"Solo se describen las primeras {MAX_COLUMNS} columnas.")
    rows, stats = _stats(runner, visible, restricted)

    lines = [f"# Dataset «{name}»", ""]
    lines.append(f"Filas visibles para el usuario: {rows if rows is not None else 'desconocido'}.")
    if restricted:
        lines.append(
            "La seguridad del dataset solo permite datos agregados"
            + (
                f" (grupos de al menos {policy.min_group_size} filas)."
                if policy.min_group_size
                else "."
            )
        )
    if hidden:
        lines.append(f"Columnas enmascaradas (no se envían): {', '.join(hidden)}.")
    lines += ["", "## Columnas"]
    lines.extend(_describe_stats(c, stats.get(c.name, {})) for c in visible)

    categorical = [c for c in visible if c.type in _CATEGORICAL][:TOP_COLUMNS]
    tops = []
    for column in categorical:
        top = _top_values(runner, column, policy)
        if top:
            values = ", ".join(f"{cell(v)} ({n})" for v, n in top)
            tops.append(f"- {_name(column)}: {values}")
    if tops:
        lines += ["", f"## Valores más frecuentes (hasta {TOP_VALUES})", *tops]

    sent_sample = 0
    if restricted:
        notes.append("Sin muestra de filas: la seguridad del dataset exige datos agregados.")
    elif sample_rows > 0 and visible:
        sample = runner(
            DatasetQuery(columns=[c.name for c in visible], limit=sample_rows), "muestra"
        )
        if sample:
            sent_sample = len(sample)
            lines += [
                "",
                f"## Muestra de {sent_sample} filas",
                _table([c.name for c in visible], sample),
            ]
    notes += runner.notes
    text = "\n".join(lines)
    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars] + "\n…(recortado)"
        notes.append("El contexto era demasiado grande y se ha recortado.")
    return AnalysisContext(
        text=text,
        rows=rows,
        columns=[c.name for c in visible],
        masked=hidden,
        sample_rows=sent_sample,
        notes=notes,
        truncated=truncated,
    )


@dataclass(frozen=True, slots=True)
class ComponentResult:
    """Datos de un componente ya calculados (agregados y con la seguridad del usuario)."""

    title: str
    type: str
    headers: list[str]
    rows: list[list[Any]]
    dropped: list[str] = field(default_factory=list)
    """Columnas quitadas por estar enmascaradas."""


def dashboard_context(
    name: str,
    filters: list[str],
    components: list[ComponentResult],
    skipped: list[str],
    texts: list[str],
    *,
    max_rows: int = MAX_COMPONENT_ROWS,
    max_chars: int = MAX_CONTEXT_CHARS,
) -> AnalysisContext:
    lines = [f"# Cuadro de mando «{name}»", ""]
    lines.append("Filtros aplicados: " + ("; ".join(filters) if filters else "ninguno") + ".")
    if skipped:
        lines.append(
            "Componentes no incluidos (sus datos no se pueden enviar al LLM): "
            + ", ".join(skipped)
            + "."
        )
    if texts:
        lines += ["", "## Notas del cuadro", *texts]
    rows_sent = 0
    masked: list[str] = []
    for component in components:
        shown = component.rows[:max_rows]
        rows_sent += len(shown)
        masked += component.dropped
        lines += ["", f"## {component.title} ({component.type})"]
        if len(component.rows) > len(shown):
            lines.append(f"Primeras {len(shown)} de {len(component.rows)} filas.")
        lines.append(_table(component.headers, shown) if component.headers else "(sin columnas)")
    text = "\n".join(lines)
    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars] + "\n…(recortado)"
    return AnalysisContext(
        text=text,
        rows=rows_sent,
        columns=[c.title for c in components],
        masked=sorted(set(masked)),
        notes=["El contexto era demasiado grande y se ha recortado."] if truncated else [],
        truncated=truncated,
    )


def example_values(  # noqa: PLR0917 (origen, columnas, política y máscara)
    source: pads.Dataset,
    columns: list[ColumnInfo],
    settings: DatasetsSettings,
    policy: DataPolicy,
    masked: set[str],
    limit: int,
) -> dict[str, list[str]]:
    """Valores más frecuentes de las columnas de texto o booleanas, tal como los ve el usuario
    (con sus grupos mínimos y agrupaciones permitidas) y sin las columnas enmascaradas."""
    if limit <= 0:
        return {}
    runner = _Runner(source, settings, policy)
    found: dict[str, list[str]] = {}
    for column in columns:
        if column.type not in _CATEGORICAL or column.name in masked:
            continue
        top = _top_values(runner, column, policy, limit)
        values = [cell(row[0]) for row in top or [] if row[0] is not None]
        if values:
            found[column.name] = values
        if len(found) >= TOP_COLUMNS * 2:
            break
    return found


def analysis_messages(context: AnalysisContext, question: str | None) -> list[Message]:
    ask = (
        question.strip()
        if question and question.strip()
        else ("Haz un análisis general de estos datos.")
    )
    return [
        Message("system", _SYSTEM),
        Message("user", f"{context.text}\n\nPregunta: {ask}"),
    ]
