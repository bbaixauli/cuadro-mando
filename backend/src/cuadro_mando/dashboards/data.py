"""De un componente y los valores de los filtros globales a la consulta sobre su dataset.

Valores de los filtros (los que manda el visor o, si faltan, el ``default`` del filtro):

- ``date_range``: ``{"from": "2026-01-01", "to": "2026-01-31"}`` (cualquiera de los dos puede
  faltar) o un atajo ``{"preset": "this_month"}`` / ``{"preset": "last_n_days", "n": 30}``. Se
  traduce a ``columna >= desde`` y ``columna < hasta + 1 día``, que vale para fechas y para
  fechas con hora.
- ``values``: lista de valores → ``columna IN (…)``; vacía, sin filtro.
- ``number_range``: ``{"min": 0, "max": 100}`` → ``>=`` y ``<=``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from cuadro_mando.dashboards.spec import Component, ComponentType, FilterType, GlobalFilter
from cuadro_mando.datasets.query import (
    Aggregate,
    DatasetQuery,
    DatasetQueryError,
    Filter,
    FilterOp,
    Order,
)


class DatePreset(StrEnum):
    TODAY = "today"
    YESTERDAY = "yesterday"
    THIS_WEEK = "this_week"
    THIS_MONTH = "this_month"
    LAST_MONTH = "last_month"
    THIS_QUARTER = "this_quarter"
    THIS_YEAR = "this_year"
    LAST_YEAR = "last_year"
    LAST_N_DAYS = "last_n_days"


MAX_DAYS = 36_600


def measure_alias(index: int) -> str:
    return f"m{index}"


def preset_range(  # noqa: PLR0911 (un caso por atajo)
    preset: DatePreset, today: dt.date, n: int | None = None
) -> tuple[dt.date, dt.date]:
    """Intervalo (ambos incluidos) de un atajo de fechas."""
    match preset:
        case DatePreset.TODAY:
            return today, today
        case DatePreset.YESTERDAY:
            day = today - dt.timedelta(days=1)
            return day, day
        case DatePreset.THIS_WEEK:
            return today - dt.timedelta(days=today.weekday()), today
        case DatePreset.THIS_MONTH:
            return today.replace(day=1), today
        case DatePreset.LAST_MONTH:
            end = today.replace(day=1) - dt.timedelta(days=1)
            return end.replace(day=1), end
        case DatePreset.THIS_QUARTER:
            month = 3 * ((today.month - 1) // 3) + 1
            return today.replace(month=month, day=1), today
        case DatePreset.THIS_YEAR:
            return today.replace(month=1, day=1), today
        case DatePreset.LAST_YEAR:
            year = today.year - 1
            return dt.date(year, 1, 1), dt.date(year, 12, 31)
        case DatePreset.LAST_N_DAYS:
            days = max(1, min(int(n or 30), MAX_DAYS))
            return today - dt.timedelta(days=days - 1), today
    raise DatasetQueryError(f"Atajo de fechas desconocido: {preset}")  # pragma: no cover


def _date(value: Any, name: str) -> dt.date | None:
    if value in (None, ""):
        return None
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        raise DatasetQueryError(f"Filtro «{name}»: fecha no válida «{value}»") from None


def date_bounds(
    f: GlobalFilter, value: Any, today: dt.date
) -> tuple[dt.date | None, dt.date | None]:
    if not isinstance(value, Mapping):
        raise DatasetQueryError(f"Filtro «{f.label}»: se esperaba un intervalo de fechas")
    if value.get("preset"):
        try:
            preset = DatePreset(value["preset"])
        except ValueError:
            raise DatasetQueryError(
                f"Filtro «{f.label}»: atajo desconocido «{value['preset']}»"
            ) from None
        return preset_range(preset, today, value.get("n"))
    return _date(value.get("from"), f.label), _date(value.get("to"), f.label)


def filter_conditions(f: GlobalFilter, column: str, value: Any, today: dt.date) -> list[Filter]:
    """Condiciones sobre ``column`` para el valor de un filtro global (vacío: sin filtro)."""
    if value is None:
        return []
    match f.type:
        case FilterType.DATE_RANGE:
            start, end = date_bounds(f, value, today)
            conditions = []
            if start is not None:
                conditions.append(Filter(column=column, op=FilterOp.GE, value=start.isoformat()))
            if end is not None:
                after = (end + dt.timedelta(days=1)).isoformat()
                conditions.append(Filter(column=column, op=FilterOp.LT, value=after))
            return conditions
        case FilterType.VALUES:
            values = value if isinstance(value, list) else [value]
            values = [v for v in values if v is not None]
            return [Filter(column=column, op=FilterOp.IN, values=values)] if values else []
        case FilterType.NUMBER_RANGE:
            if not isinstance(value, Mapping):
                raise DatasetQueryError(f"Filtro «{f.label}»: se esperaba un rango {{min, max}}")
            conditions = []
            if value.get("min") is not None:
                conditions.append(Filter(column=column, op=FilterOp.GE, value=value["min"]))
            if value.get("max") is not None:
                conditions.append(Filter(column=column, op=FilterOp.LE, value=value["max"]))
            return conditions


def component_query(
    component: Component,
    filters: list[GlobalFilter],
    values: Mapping[str, Any],
    today: dt.date,
) -> DatasetQuery:
    """Consulta del componente con los filtros globales que lo afectan."""
    data = component.data
    if data is None:
        raise DatasetQueryError(f"El componente «{component.id}» no tiene datos")
    conditions = list(data.filters)
    for f in filters:
        value = values.get(f.id, f.default)
        for target in f.targets:
            if target.component_id == component.id:
                conditions += filter_conditions(f, target.column, value, today)
    if data.measures:
        aggregates = [
            Aggregate(func=m.func, column=m.column, alias=measure_alias(i))
            for i, m in enumerate(data.measures)
        ]
        order = list(data.sort)
        if not order and component.type in {
            ComponentType.LINE,
            ComponentType.AREA,
            ComponentType.KPI,
        }:
            order = [Order(column=d) for d in data.dimensions]  # eje temporal en orden
        return DatasetQuery(
            group_by=list(data.dimensions),
            aggregates=aggregates,
            filters=conditions,
            order_by=order,
            limit=data.limit,
        )
    return DatasetQuery(
        columns=list(data.columns) or None,
        filters=conditions,
        order_by=list(data.sort),
        limit=data.limit,
    )
