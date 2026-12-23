"""Consulta de un dataset expresada en la URL (``GET /datasets/{id}/data``).

Sintaxis, pensada para integraciones y para escribirse a mano:

- ``columns=provincia,importe``: columnas a devolver (sin agrupar).
- ``filter=columna:operador:valor`` (repetible): ``provincia:eq:Valencia``,
  ``importe:ge:100``, ``provincia:in:Valencia|Alicante``, ``fecha:between:2026-01-01|2026-01-31``,
  ``nombre:contains:sur``, ``baja:is_null``. Los valores son texto y se convierten al tipo de la
  columna; en ``in``, ``not_in`` y ``between`` se separan con ``|``.
- ``group_by=provincia`` y ``aggregate=funcion[:columna[:alias]]`` (repetible): ``count``,
  ``sum:importe``, ``avg:importe:media``.
- ``sort=-importe,provincia``: orden (``-`` delante, descendente).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from cuadro_mando.datasets.query import (
    Aggregate,
    AggregateFunc,
    DatasetQuery,
    DatasetQueryError,
    Filter,
    FilterOp,
    Order,
)

LIST_SEPARATOR = "|"
_LIST_OPS = {FilterOp.IN, FilterOp.NOT_IN, FilterOp.BETWEEN}
_NO_VALUE_OPS = {FilterOp.IS_NULL, FilterOp.NOT_NULL}


def _names(value: str | None) -> list[str]:
    return [n.strip() for n in (value or "").split(",") if n.strip()]


def parse_filter(text: str) -> Filter:
    column, _, rest = text.partition(":")
    op_text, _, value = rest.partition(":")
    try:
        op = FilterOp(op_text.strip().lower() or FilterOp.EQ)
    except ValueError:
        ops = ", ".join(o.value for o in FilterOp)
        raise DatasetQueryError(f"Filtro «{text}»: operador desconocido (usa {ops})") from None
    data: dict[str, Any] = {"column": column.strip(), "op": op}
    if op in _LIST_OPS:
        data["values"] = value.split(LIST_SEPARATOR)
    elif op not in _NO_VALUE_OPS and value != "":
        data["value"] = value
    try:
        return Filter.model_validate(data)
    except ValidationError as exc:
        raise DatasetQueryError(f"Filtro «{text}»: {_first(exc)}") from None


def parse_aggregate(text: str) -> Aggregate:
    func, _, rest = text.partition(":")
    column, _, alias = rest.partition(":")
    try:
        return Aggregate(
            func=AggregateFunc(func.strip().lower()),
            column=column.strip() or None,
            alias=alias.strip() or None,
        )
    except ValueError as exc:
        message = _first(exc) if isinstance(exc, ValidationError) else "función desconocida"
        raise DatasetQueryError(f"Agregación «{text}»: {message}") from None


def parse_sort(value: str | None) -> list[Order]:
    return [
        Order(column=name.removeprefix("-"), desc=name.startswith("-")) for name in _names(value)
    ]


def url_query(  # noqa: PLR0917 (un parámetro por parte de la consulta)
    columns: str | None,
    filters: Sequence[str],
    group_by: str | None,
    aggregates: Sequence[str],
    sort: str | None,
    limit: int,
    offset: int,
) -> DatasetQuery:
    """``DatasetQuery`` equivalente a los parámetros de la URL (o ``DatasetQueryError``)."""
    try:
        return DatasetQuery(
            columns=_names(columns) or None,
            filters=[parse_filter(f) for f in filters],
            group_by=_names(group_by),
            aggregates=[parse_aggregate(a) for a in aggregates],
            order_by=parse_sort(sort),
            limit=limit,
            offset=offset,
        )
    except ValidationError as exc:
        raise DatasetQueryError(_first(exc)) from None


def _first(exc: ValidationError) -> str:
    error = exc.errors()[0]
    return str(error.get("msg", "no válido")).removeprefix("Value error, ")
