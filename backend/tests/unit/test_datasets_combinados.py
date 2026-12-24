"""Datasets combinados: definición, cruce en DuckDB y seguridad de cada componente."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pyarrow.dataset as pads
import pytest
from pydantic import ValidationError

from cuadro_mando.config import DatasetsSettings
from cuadro_mando.datasets.combined import (
    CombinedDefinition,
    CombinedSource,
    Component,
    combined_policy,
)
from cuadro_mando.datasets.query import (
    Aggregate,
    AggregateFunc,
    DataPolicy,
    DataPolicyError,
    DatasetQuery,
    DatasetQueryError,
    Filter,
    FilterOp,
    Order,
    count,
    run,
)

SETTINGS = DatasetsSettings()

VENTAS = pa.table(
    {
        "provincia": ["Valencia", "Alicante", "Castellón", "Valencia", "Madrid"],
        "importe": [100.0, 50.0, 30.0, 20.0, 70.0],
        "delegado_id": [1, 2, 3, 1, 9],
    }
)
DELEGADOS = pa.table({"id": ["1", "2", "3"], "delegado": ["Ana", "Luis", "Marta"]})
OBJETIVOS = pa.table({"provincia": ["Valencia", "Alicante"], "objetivo": [150.0, 40.0]})


def _definicion(**cambios: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "sources": [
            {"alias": "v", "dataset_id": 1},
            {
                "alias": "d",
                "dataset_id": 2,
                "join": "left",
                "on": [{"source": "v", "column": "delegado_id", "other_column": "id"}],
            },
            {
                "alias": "o",
                "dataset_id": 3,
                "join": "inner",
                "on": [{"source": "v", "column": "provincia", "other_column": "provincia"}],
            },
        ],
        "columns": [
            {"source": "v", "column": "provincia", "name": "provincia"},
            {"source": "v", "column": "importe", "name": "importe"},
            {"source": "d", "column": "delegado", "name": "delegado"},
            {"source": "o", "column": "objetivo", "name": "objetivo"},
        ],
    }
    return base | cambios


def _origen(definicion: dict[str, Any], **politicas: DataPolicy) -> CombinedSource:
    tablas = {"v": VENTAS, "d": DELEGADOS, "o": OBJETIVOS}
    parsed = CombinedDefinition.model_validate(definicion)
    componentes = [
        Component(
            alias=s.alias,
            dataset_id=s.dataset_id,
            dataset_name=s.alias,
            source=pads.dataset(tablas[s.alias]),
            policy=politicas.get(s.alias, DataPolicy()),
            snapshot_id=s.dataset_id,
        )
        for s in parsed.sources
    ]
    return CombinedSource(parsed, componentes)


def _filas(origen: CombinedSource, spec: DatasetQuery | None = None, **kw: Any) -> list[list[Any]]:
    spec = spec or DatasetQuery(order_by=[Order(column="provincia"), Order(column="importe")])
    return run(origen, spec, SETTINGS, **kw).rows


def test_cruce_inner_y_left_con_tipos_distintos() -> None:
    # delegado_id (entero) se compara con id (texto) como texto.
    filas = _filas(_origen(_definicion()))
    assert filas == [
        ["Alicante", 50.0, "Luis", 40.0],
        ["Valencia", 20.0, "Ana", 150.0],
        ["Valencia", 100.0, "Ana", 150.0],
    ]


def test_left_conserva_las_filas_sin_pareja() -> None:
    definicion = _definicion(
        sources=_definicion()["sources"][:2],
        columns=_definicion()["columns"][:3],
    )
    filas = _filas(_origen(definicion))
    assert ["Madrid", 70.0, None] in filas
    assert len(filas) == 5


def test_la_seguridad_de_fila_de_cada_componente_se_aplica_antes_del_cruce() -> None:
    solo_valencia = DataPolicy(
        row_filter=[[Filter(column="provincia", op=FilterOp.IN, values=["Valencia"])]]
    )
    sin_luis = DataPolicy(row_filter=[[Filter(column="id", op=FilterOp.IN, values=["1", "3"])]])
    origen = _origen(_definicion(), v=solo_valencia, d=sin_luis)
    assert [f[0] for f in _filas(origen)] == ["Valencia", "Valencia"]
    # Un componente sin filas visibles vacía un cruce inner.
    nada = DataPolicy(row_filter=[])
    assert _filas(_origen(_definicion(), o=nada)) == []
    # …y deja vacías sus columnas en uno left.
    definicion = _definicion(
        sources=_definicion()["sources"][:2], columns=_definicion()["columns"][:3]
    )
    assert {f[2] for f in _filas(_origen(definicion, d=nada))} == {None}


def test_filtros_agregaciones_y_recuento_sobre_el_cruce() -> None:
    origen = _origen(_definicion())
    spec = DatasetQuery(
        group_by=["delegado"],
        aggregates=[Aggregate(func=AggregateFunc.SUM, column="importe", alias="total")],
        filters=[Filter(column="importe", op=FilterOp.GE, value=30)],
        order_by=[Order(column="delegado")],
        with_total=True,
    )
    resultado = run(origen, spec, SETTINGS)
    assert resultado.rows == [["Ana", 100.0], ["Luis", 50.0]]
    assert resultado.total == 2
    assert count(origen, spec, SETTINGS) == 2


def test_una_columna_que_ya_no_existe_es_un_error_claro() -> None:
    definicion = _definicion()
    definicion["columns"][2] = {"source": "d", "column": "nombre", "name": "delegado"}
    with pytest.raises(DatasetQueryError, match="«nombre» ya no existe en «d»"):
        _origen(definicion)
    definicion = _definicion()
    definicion["sources"][1]["on"][0]["other_column"] = "codigo"
    with pytest.raises(DatasetQueryError, match="«codigo» ya no existe"):
        _filas(_origen(definicion))


@pytest.mark.parametrize(
    ("cambio", "mensaje"),
    [
        ({"sources": [{"alias": "v", "dataset_id": 1}]}, "at least 2"),
        (
            {
                "sources": [
                    {"alias": "v", "dataset_id": 1},
                    {"alias": "v", "dataset_id": 2, "join": "inner", "on": []},
                ]
            },
            "repetido",
        ),
        (
            {
                "sources": [
                    {"alias": "v", "dataset_id": 1},
                    {"alias": "d", "dataset_id": 2},
                ]
            },
            "Indica cómo se une",
        ),
        (
            {
                "sources": [
                    {"alias": "v", "dataset_id": 1},
                    {
                        "alias": "d",
                        "dataset_id": 2,
                        "join": "inner",
                        "on": [{"source": "x", "column": "a", "other_column": "b"}],
                    },
                ]
            },
            "componentes anteriores",
        ),
        ({"columns": [{"source": "v", "column": "a", "name": "A"}] * 2}, "mismo nombre"),
        ({"columns": [{"source": "z", "column": "a", "name": "a"}]}, "no existe"),
        ({"sources": [{"alias": "1v", "dataset_id": 1}] * 2}, "alias"),
    ],
)
def test_definiciones_no_validas(cambio: dict[str, Any], mensaje: str) -> None:
    with pytest.raises(ValidationError, match=mensaje):
        CombinedDefinition.model_validate(_definicion(**cambio))


def test_politica_del_resultado() -> None:
    definicion = CombinedDefinition.model_validate(_definicion())
    libre = DataPolicy()
    assert combined_policy(definicion, [libre, libre, libre]) == DataPolicy()

    agregada = DataPolicy(
        require_aggregation=True,
        allowed_group_by=frozenset({"provincia"}),
        min_group_size=3,
    )
    otra = DataPolicy(require_aggregation=True, allowed_group_by=frozenset(), min_group_size=5)
    politica = combined_policy(definicion, [agregada, libre, otra])
    # Solo se agrupa por las columnas que permite el componente que exige agregación; las de
    # componentes libres (delegado) aislarían filas.
    assert politica == DataPolicy(
        require_aggregation=True, allowed_group_by=frozenset({"provincia"}), min_group_size=5
    )
    origen = _origen(_definicion())
    with pytest.raises(DataPolicyError, match="Solo puedes consultar datos agregados"):
        run(origen, DatasetQuery(), SETTINGS, politica)
    with pytest.raises(DataPolicyError, match="agrupar por: delegado"):
        run(
            origen,
            DatasetQuery(group_by=["delegado"], aggregates=[Aggregate(func=AggregateFunc.COUNT)]),
            SETTINGS,
            politica,
        )


def test_ida_y_vuelta_en_json() -> None:
    origen = _origen(
        _definicion(),
        v=DataPolicy(row_filter=[[Filter(column="provincia", op=FilterOp.EQ, value="Valencia")]]),
    )
    data = origen.to_json()
    assert [c["snapshot_id"] for c in data["components"]] == [1, 2, 3]
    assert data["components"][0]["policy"]["row_filter"][0][0]["value"] == "Valencia"
    assert CombinedDefinition.model_validate(data["definition"]) == origen.definition
