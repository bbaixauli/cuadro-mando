"""Constructor de consultas DuckDB sobre datasets y su ejecución sobre datos en memoria."""

from __future__ import annotations

import datetime as dt
import decimal

import pyarrow as pa
import pyarrow.dataset as pads
import pytest

from cuadro_mando.config import DatasetsSettings
from cuadro_mando.datasets.query import (
    Aggregate,
    AggregateFunc,
    DataPolicy,
    DataPolicyError,
    DatasetQuery,
    DatasetQueryError,
    Filter,
    FilterOp,
    build,
    run,
)

D = decimal.Decimal
SETTINGS = DatasetsSettings(query_max_rows=50)
TABLA = pa.table(
    {
        "provincia": ["Valencia", "Alicante", "Valencia", "Castellón", None],
        "fecha": pa.array([dt.date(2026, 1, d) for d in (1, 2, 3, 4, 5)], pa.date32()),
        "importe": pa.array(
            [D("10.50"), D("20.00"), D("5.25"), D("100.00"), D("1.00")], pa.decimal128(10, 2)
        ),
        "unidades": [1, 2, 3, 4, 5],
        "nota": ["50% dto", "normal", "100%", "normal", "x"],
        "momento": pa.array(
            [dt.datetime(2026, 1, d, 10, tzinfo=dt.UTC) for d in (1, 2, 3, 4, 5)],
            pa.timestamp("us", tz="UTC"),
        ),
    }
)


def _run(**spec: object) -> list[list[object]]:
    return run(pads.dataset(TABLA), DatasetQuery.model_validate(spec), SETTINGS).rows


def test_todas_las_columnas_con_orden_estable() -> None:
    resultado = run(pads.dataset(TABLA), DatasetQuery(limit=2), SETTINGS)
    assert [c for c, _ in resultado.columns] == [
        "provincia",
        "fecha",
        "importe",
        "unidades",
        "nota",
        "momento",
    ]
    assert [r[0] for r in resultado.rows] == ["Alicante", "Castellón"]
    assert resultado.rows[0][2] == "20.00"  # decimales como texto


def test_filtros_con_tipos_y_valores_enlazados() -> None:
    assert _run(
        columns=["unidades"],
        filters=[
            {"column": "fecha", "op": "ge", "value": "2026-01-02"},
            {"column": "importe", "op": "lt", "value": "50"},
        ],
    ) == [[2], [3], [5]]
    assert _run(columns=["unidades"], filters=[{"column": "provincia", "op": "is_null"}]) == [[5]]
    assert _run(
        columns=["unidades"],
        filters=[{"column": "provincia", "op": "in", "values": ["Alicante", "Castellón"]}],
    ) == [[2], [4]]
    assert _run(
        columns=["unidades"],
        filters=[{"column": "unidades", "op": "between", "values": [2, "3"]}],
    ) == [[2], [3]]
    assert _run(
        columns=["unidades"],
        filters=[{"column": "momento", "op": "lt", "value": "2026-01-02T12:00:00+00:00"}],
    ) == [[1], [2]]


def test_contiene_y_empieza_por_sin_comodines() -> None:
    # «%» del valor es literal: no casa con todo.
    assert _run(
        columns=["unidades"], filters=[{"column": "nota", "op": "contains", "value": "%"}]
    ) == [
        [1],
        [3],
    ]
    assert _run(
        columns=["unidades"], filters=[{"column": "nota", "op": "contains", "value": "DTO"}]
    ) == [[1]]
    assert _run(
        columns=["unidades"], filters=[{"column": "provincia", "op": "starts_with", "value": "Val"}]
    ) == [[1], [3]]


def test_los_valores_no_se_interpretan_como_sql() -> None:
    malicioso = "x' OR '1'='1"
    assert _run(filters=[{"column": "provincia", "value": malicioso}]) == []
    construida = build(
        DatasetQuery(filters=[Filter(column="provincia", value=malicioso)]),
        TABLA.schema,
        max_rows=10,
    )
    assert malicioso not in construida.sql
    assert construida.params == [malicioso]


def test_agrupacion_agregaciones_y_orden() -> None:
    resultado = run(
        pads.dataset(TABLA),
        DatasetQuery.model_validate(
            {
                "group_by": ["provincia"],
                "aggregates": [
                    {"func": "sum", "column": "importe", "alias": "total"},
                    {"func": "count"},
                    {"func": "max", "column": "fecha"},
                ],
                "filters": [{"column": "provincia", "op": "not_null"}],
                "order_by": [{"column": "total", "desc": True}],
                "with_total": True,
            }
        ),
        SETTINGS,
    )
    assert [c for c, _ in resultado.columns] == ["provincia", "total", "count", "max_fecha"]
    assert resultado.rows == [
        ["Castellón", "100.00", 1, "2026-01-04"],
        ["Alicante", "20.00", 1, "2026-01-02"],
        ["Valencia", "15.75", 2, "2026-01-03"],
    ]
    assert resultado.total == 3


def test_paginacion_y_limite_maximo() -> None:
    primera = run(pads.dataset(TABLA), DatasetQuery(columns=["unidades"], limit=2), SETTINGS)
    segunda = run(
        pads.dataset(TABLA), DatasetQuery(columns=["unidades"], limit=2, offset=2), SETTINGS
    )
    assert primera.rows + segunda.rows == [[1], [2], [3], [4]]
    grande = run(pads.dataset(TABLA), DatasetQuery(limit=10_000), SETTINGS)
    assert grande.limit == 50


@pytest.mark.parametrize(
    ("spec", "mensaje"),
    [
        ({"columns": ["no_existe"]}, "no existe"),
        ({"filters": [{"column": "x", "value": 1}]}, "no existe"),
        ({"order_by": [{"column": "unidades"}], "columns": ["fecha"]}, "ordena"),
        ({"aggregates": [{"func": "sum", "column": "provincia"}]}, "No se puede usar sum"),
        (
            {"aggregates": [{"func": "count"}, {"func": "count", "alias": "count"}]},
            "repetidas",
        ),
        ({"columns": ['provincia" FROM src; --']}, "no existe"),
    ],
)
def test_especificaciones_no_validas(spec: dict[str, object], mensaje: str) -> None:
    with pytest.raises(DatasetQueryError, match=mensaje):
        build(DatasetQuery.model_validate(spec), TABLA.schema, max_rows=10)


def test_valor_que_no_encaja_con_el_tipo() -> None:
    with pytest.raises(DatasetQueryError, match="no válido"):
        _run(filters=[{"column": "fecha", "value": "ayer"}])


@pytest.mark.parametrize(
    "spec",
    [
        {"filters": [{"column": "a", "op": "in"}]},
        {"filters": [{"column": "a", "op": "between", "values": [1]}]},
        {"filters": [{"column": "a", "op": "eq"}]},
        {"aggregates": [{"func": "sum"}]},
    ],
)
def test_validacion_de_la_especificacion(spec: dict[str, object]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 (error de validación de pydantic)
        DatasetQuery.model_validate(spec)


def test_politica_de_datos() -> None:
    politica = DataPolicy(
        mandatory_filters=[Filter(column="provincia", value="Valencia")],
        allowed_group_by=frozenset({"provincia"}),
    )
    # El filtro obligatorio se aplica aunque el cliente pida otra cosa.
    resultado = run(
        pads.dataset(TABLA),
        DatasetQuery.model_validate(
            {"columns": ["unidades"], "filters": [{"column": "unidades", "op": "ge", "value": 1}]}
        ),
        SETTINGS,
        politica,
    )
    assert resultado.rows == [[1], [3]]
    with pytest.raises(DatasetQueryError, match="agrupar por: fecha"):
        build(DatasetQuery(group_by=["fecha"]), TABLA.schema, max_rows=10, policy=politica)


# --- Seguridad de fila (#21) ---------------------------------------------------------------------


def _ids(table: pa.Table, policy: DataPolicy) -> list[int]:
    result = run(
        pads.dataset(table), DatasetQuery(columns=["id"], order_by=[]), DatasetsSettings(), policy
    )
    return [r[0] for r in result.rows]


def test_filtro_de_fila_en_forma_normal_disyuntiva() -> None:
    tabla = pa.table(
        {
            "id": [1, 2, 3, 4],
            "provincia": ["V", "A", "V", "C"],
            "canal": ["web", "web", "tienda", "web"],
        }
    )
    valencia_web = [
        Filter(column="provincia", op=FilterOp.IN, values=["V"]),
        Filter(column="canal", op=FilterOp.IN, values=["web"]),
    ]
    castellon = [Filter(column="provincia", op=FilterOp.IN, values=["C"])]

    assert _ids(tabla, DataPolicy()) == [1, 2, 3, 4]
    assert _ids(tabla, DataPolicy(row_filter=[valencia_web])) == [1]
    assert _ids(tabla, DataPolicy(row_filter=[valencia_web, castellon])) == [1, 4]
    assert _ids(tabla, DataPolicy(row_filter=[])) == []  # deny by default
    assert _ids(tabla, DataPolicy(row_filter=[[]])) == [1, 2, 3, 4]  # grupo sin condiciones


def test_la_politica_se_serializa_para_las_exportaciones_asincronas() -> None:
    politica = DataPolicy(
        row_filter=[[Filter(column="provincia", op=FilterOp.IN, values=["V", "A"])]],
        allowed_group_by=frozenset({"provincia"}),
    )
    assert DataPolicy.from_json(politica.to_json()) == politica
    assert DataPolicy.from_json(None) == DataPolicy()


# --- Agregación obligatoria (#22) ----------------------------------------------------------------

AGREGADA = DataPolicy(
    require_aggregation=True, allowed_group_by=frozenset({"provincia"}), min_group_size=2
)


def test_agregacion_obligatoria_rechaza_el_detalle_y_columnas_no_permitidas() -> None:
    tabla = pads.dataset(
        pa.table({"id": [1, 2, 3], "provincia": ["V", "V", "A"], "importe": [10, 20, 5]})
    )
    with pytest.raises(DataPolicyError, match="Solo puedes consultar datos agregados"):
        run(tabla, DatasetQuery(), DatasetsSettings(), AGREGADA)
    with pytest.raises(DataPolicyError, match="agrupar por: id"):
        run(tabla, DatasetQuery(group_by=["id"]), DatasetsSettings(), AGREGADA)
    with pytest.raises(DataPolicyError, match="filtrar por: importe"):
        run(
            tabla,
            DatasetQuery(
                group_by=["provincia"],
                filters=[Filter(column="importe", op=FilterOp.GT, value=1)],
            ),
            DatasetsSettings(),
            AGREGADA,
        )

    total = run(
        tabla,
        DatasetQuery(
            group_by=["provincia"],
            aggregates=[Aggregate(func=AggregateFunc.SUM, column="importe", alias="total")],
            filters=[Filter(column="provincia", op=FilterOp.IN, values=["V", "A"])],
        ),
        DatasetsSettings(),
        AGREGADA,
    )
    # El grupo «A» (una fila) no llega al tamaño mínimo.
    assert total.rows == [["V", "30"]]  # suma de enteros: HUGEINT, viaja como texto
    gran_total = run(
        tabla,
        DatasetQuery(aggregates=[Aggregate(func=AggregateFunc.COUNT, alias="n")]),
        DatasetsSettings(),
        AGREGADA,
    )
    assert gran_total.rows == [[3]]
