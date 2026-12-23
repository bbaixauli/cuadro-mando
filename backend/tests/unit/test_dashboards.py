"""Especificación de cuadros de mando y traducción de componentes y filtros a consultas."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from pydantic import ValidationError

from cuadro_mando.dashboards.data import DatePreset, component_query, preset_range
from cuadro_mando.dashboards.spec import Component, DashboardSpec, GlobalFilter
from cuadro_mando.datasets.query import DatasetQueryError, FilterOp

HOY = dt.date(2026, 5, 20)  # miércoles


def _barras(**data: Any) -> dict[str, Any]:
    return {
        "id": "ventas",
        "type": "bar",
        "data": {
            "dataset_id": 1,
            "dimensions": ["provincia"],
            "measures": [{"func": "sum", "column": "importe"}],
        }
        | data,
    }


def test_especificacion_vacia_por_defecto() -> None:
    spec = DashboardSpec()
    assert spec.version == 1
    assert spec.components == []
    assert spec.dataset_ids() == set()


@pytest.mark.parametrize(
    ("componente", "mensaje"),
    [
        ({"id": "t", "type": "text", "text": "Hola", "data": _barras()["data"]}, "no lleva datos"),
        ({"id": "k", "type": "kpi"}, "necesita datos"),
        (_barras(measures=[]), "al menos una medida"),
        (_barras(dimensions=[]), "una o dos dimensiones"),
        (_barras(dimensions=["a", "b", "c"]), "una o dos dimensiones"),
        ({**_barras(), "type": "pie", "data": _barras(dimensions=[])["data"]}, "exactamente una"),
        ({**_barras(), "type": "kpi", "data": _barras(dimensions=["a", "b"])["data"]}, "KPI"),
        ({**_barras(), "type": "pivot"}, "filas y columnas"),
        ({**_barras(), "type": "table", "data": _barras(columns=["a"])["data"]}, "no ambas"),
        ({**_barras(), "position": {"x": 10, "w": 4}}, "rejilla"),
        (_barras(measures=[{"func": "sum"}]), "necesita columna"),
        ({**_barras(), "id": "con espacio"}, "pattern"),
    ],
)
def test_componentes_no_validos(componente: dict[str, Any], mensaje: str) -> None:
    with pytest.raises(ValidationError, match=mensaje):
        Component.model_validate(componente)


def test_componentes_validos() -> None:
    Component.model_validate({"id": "t", "type": "text", "text": "# Título"})
    Component.model_validate({"id": "tabla", "type": "table", "data": {"dataset_id": 1}})
    kpi = {"dataset_id": 1, "measures": [{"func": "count"}]}
    Component.model_validate({"id": "k", "type": "kpi", "data": kpi})


def test_ids_repetidos_y_destinos_de_filtros() -> None:
    with pytest.raises(ValidationError, match="Componentes repetidos: ventas"):
        DashboardSpec.model_validate({"components": [_barras(), _barras()]})
    filtro = {
        "id": "f",
        "label": "Fecha",
        "type": "date_range",
        "targets": [{"component_id": "texto", "column": "fecha"}],
    }
    texto = {"id": "texto", "type": "text", "text": "…"}
    with pytest.raises(ValidationError, match="sin datos o que no existe: texto"):
        DashboardSpec.model_validate({"components": [_barras(), texto], "filters": [filtro]})
    with pytest.raises(ValidationError, match="Filtros repetidos"):
        DashboardSpec.model_validate({"filters": [filtro | {"targets": []}] * 2})


def test_origen_de_valores_y_fuentes() -> None:
    with pytest.raises(ValidationError, match="dataset o de una tabla"):
        GlobalFilter.model_validate(
            {"id": "f", "label": "P", "type": "values", "source": {"dataset_id": 1, "table_id": 2}}
        )
    with pytest.raises(ValidationError, match="columna del dataset"):
        GlobalFilter.model_validate(
            {"id": "f", "label": "P", "type": "values", "source": {"dataset_id": 1}}
        )
    spec = DashboardSpec.model_validate(
        {
            "components": [_barras()],
            "filters": [
                {
                    "id": "a",
                    "label": "A",
                    "type": "values",
                    "source": {"dataset_id": 7, "column": "x"},
                },
                {
                    "id": "b",
                    "label": "B",
                    "type": "values",
                    "source": {"table_id": 3, "value_column": "v"},
                },
            ],
        }
    )
    assert spec.dataset_ids() == {1, 7}
    assert spec.table_ids() == {3}
    assert spec.component("ventas") is not None
    assert spec.component("otro") is None


@pytest.mark.parametrize(
    ("atajo", "desde", "hasta"),
    [
        (DatePreset.TODAY, "2026-05-20", "2026-05-20"),
        (DatePreset.YESTERDAY, "2026-05-19", "2026-05-19"),
        (DatePreset.THIS_WEEK, "2026-05-18", "2026-05-20"),
        (DatePreset.THIS_MONTH, "2026-05-01", "2026-05-20"),
        (DatePreset.LAST_MONTH, "2026-04-01", "2026-04-30"),
        (DatePreset.THIS_QUARTER, "2026-04-01", "2026-05-20"),
        (DatePreset.THIS_YEAR, "2026-01-01", "2026-05-20"),
        (DatePreset.LAST_YEAR, "2025-01-01", "2025-12-31"),
        (DatePreset.LAST_N_DAYS, "2026-04-21", "2026-05-20"),
    ],
)
def test_atajos_de_fechas(atajo: DatePreset, desde: str, hasta: str) -> None:
    assert preset_range(atajo, HOY) == (dt.date.fromisoformat(desde), dt.date.fromisoformat(hasta))


def test_ultimos_n_dias_y_mes_anterior_en_enero() -> None:
    assert preset_range(DatePreset.LAST_N_DAYS, HOY, 7)[0] == dt.date(2026, 5, 14)
    assert preset_range(DatePreset.LAST_MONTH, dt.date(2026, 1, 15)) == (
        dt.date(2025, 12, 1),
        dt.date(2025, 12, 31),
    )


FILTROS = [
    {
        "id": "fecha",
        "label": "Fecha",
        "type": "date_range",
        "targets": [{"component_id": "ventas", "column": "fecha"}],
        "default": {"preset": "this_month"},
    },
    {
        "id": "prov",
        "label": "Provincia",
        "type": "values",
        "targets": [{"component_id": "ventas", "column": "provincia"}],
    },
    {
        "id": "importe",
        "label": "Importe",
        "type": "number_range",
        "targets": [{"component_id": "otro", "column": "importe"}],
    },
]


def _consulta(valores: dict[str, Any], **componente: Any) -> Any:
    otro = _barras() | {"id": "otro"}
    spec = DashboardSpec.model_validate(
        {
            "components": [_barras() | componente, otro],
            "filters": FILTROS,
        }
    )
    component = spec.component("ventas")
    assert component is not None
    return component_query(component, spec.filters, valores, HOY)


def test_consulta_con_filtros_globales() -> None:
    consulta = _consulta({"prov": ["Valencia", None]})
    assert consulta.group_by == ["provincia"]
    assert [(a.func, a.column, a.alias) for a in consulta.aggregates] == [("sum", "importe", "m0")]
    assert [(f.column, f.op, f.value or f.values) for f in consulta.filters] == [
        ("fecha", FilterOp.GE, "2026-05-01"),
        ("fecha", FilterOp.LT, "2026-05-21"),
        ("provincia", FilterOp.IN, ["Valencia"]),
    ]
    assert consulta.order_by == []  # barras: sin orden por defecto

    # Valores explícitos: intervalo abierto, lista vacía (sin filtro); el rango es de otro.
    consulta = _consulta({"fecha": {"from": "2026-01-01"}, "prov": [], "importe": {"min": 1}})
    assert [(f.column, f.op) for f in consulta.filters] == [("fecha", FilterOp.GE)]
    # Sin valor ni inicial: sin filtro.
    assert _consulta({"fecha": None}).filters == []


def test_consulta_de_lineas_y_tablas() -> None:
    lineas = _consulta({"fecha": None}, type="line", position={"x": 0})
    assert [o.column for o in lineas.order_by] == ["provincia"]
    tabla = _consulta(
        {"fecha": None},
        type="table",
        data={"dataset_id": 1, "columns": ["a", "b"], "limit": 50},
    )
    assert tabla.columns == ["a", "b"]
    assert tabla.aggregates == []
    assert tabla.limit == 50


@pytest.mark.parametrize(
    ("valor", "mensaje"),
    [
        ({"fecha": "2026-01-01"}, "intervalo de fechas"),
        ({"fecha": {"from": "ayer"}}, "fecha no válida"),
        ({"fecha": {"preset": "siempre"}}, "atajo desconocido"),
    ],
)
def test_valores_de_filtro_no_validos(valor: dict[str, Any], mensaje: str) -> None:
    with pytest.raises(DatasetQueryError, match=mensaje):
        _consulta(valor)


def test_campos_desconocidos() -> None:
    with pytest.raises(ValidationError, match="Extra inputs"):
        Component.model_validate(_barras() | {"titulo": "errata"})
