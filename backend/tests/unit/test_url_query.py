"""Consulta de un dataset escrita en la URL (API de descarga)."""

from __future__ import annotations

import pytest

from cuadro_mando.datasets.query import AggregateFunc, DatasetQueryError, FilterOp
from cuadro_mando.datasets.url_query import parse_aggregate, parse_filter, url_query


@pytest.mark.parametrize(
    ("texto", "op", "value", "values"),
    [
        ("provincia:eq:Valencia", FilterOp.EQ, "Valencia", None),
        ("provincia::Valencia", FilterOp.EQ, "Valencia", None),
        ("url:eq:http://x:80", FilterOp.EQ, "http://x:80", None),
        ("importe:GE:100", FilterOp.GE, "100", None),
        ("provincia:in:Valencia|Alicante", FilterOp.IN, None, ["Valencia", "Alicante"]),
        (
            "fecha:between:2026-01-01|2026-01-31",
            FilterOp.BETWEEN,
            None,
            ["2026-01-01", "2026-01-31"],
        ),
        ("baja:is_null", FilterOp.IS_NULL, None, None),
        ("nombre:contains:sur", FilterOp.CONTAINS, "sur", None),
    ],
)
def test_filtros(texto: str, op: FilterOp, value: object, values: object) -> None:
    f = parse_filter(texto)
    assert (f.op, f.value, f.values) == (op, value, values)


@pytest.mark.parametrize(
    ("texto", "mensaje"),
    [
        ("provincia:parecido:x", "operador desconocido"),
        ("fecha:between:2026-01-01", "dos valores"),
        ("importe:ge", "necesita «value»"),
        (":eq:x", "provincia|at least 1|String should have"),
    ],
)
def test_filtros_no_validos(texto: str, mensaje: str) -> None:
    with pytest.raises(DatasetQueryError, match=mensaje):
        parse_filter(texto)


def test_agregaciones() -> None:
    assert parse_aggregate("count").func == AggregateFunc.COUNT
    suma = parse_aggregate("sum:importe:total")
    assert (suma.func, suma.column, suma.name) == (AggregateFunc.SUM, "importe", "total")
    assert parse_aggregate("count::filas").name == "filas"
    with pytest.raises(DatasetQueryError, match="función desconocida"):
        parse_aggregate("mediana:importe")
    with pytest.raises(DatasetQueryError, match="necesita columna"):
        parse_aggregate("sum")


def test_consulta_completa() -> None:
    q = url_query(
        " provincia , importe ",
        ["importe:ge:100"],
        None,
        [],
        "-importe,provincia",
        500,
        10,
    )
    assert q.columns == ["provincia", "importe"]
    assert [(o.column, o.desc) for o in q.order_by] == [("importe", True), ("provincia", False)]
    assert (q.limit, q.offset) == (500, 10)
    agrupada = url_query(None, [], "provincia", ["sum:importe"], None, 1, 0)
    assert agrupada.columns is None
    assert agrupada.group_by == ["provincia"]
