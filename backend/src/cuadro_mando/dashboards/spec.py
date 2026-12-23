"""Especificación de un cuadro de mando (JSON versionado).

Un cuadro de mando es una rejilla de 12 columnas con **componentes** (KPI, gráficos, tablas,
texto) y **filtros globales**. Cada componente con datos define su consulta sobre un dataset
(dimensiones, medidas, filtros propios, orden y límite) y cada filtro global indica a qué campo de
qué componentes afecta, aunque usen datasets distintos.

El esquema JSON (``DashboardSpec.model_json_schema()``) se publica en
``GET /api/v1/dashboards/schema``; además de él, ``DashboardSpec`` valida la coherencia (ids
únicos, posiciones dentro de la rejilla, vínculos a componentes que existen…).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from cuadro_mando.datasets.query import AggregateFunc, ColumnName, Filter, Order
from cuadro_mando.queries.params import COLUMN_FORMAT

SPEC_VERSION: Final = 1
GRID_COLUMNS = 12
MAX_COMPONENTS = 60
MAX_FILTERS = 20
MAX_TEXT = 20_000

ItemId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")]
Label = Annotated[str, Field(max_length=200)]
Format = Annotated[str, Field(pattern=COLUMN_FORMAT)]


class _Strict(BaseModel):
    """Rechaza campos desconocidos: una errata no debe perderse en silencio."""

    model_config = ConfigDict(extra="forbid")


class ComponentType(StrEnum):
    KPI = "kpi"
    LINE = "line"
    BAR = "bar"
    AREA = "area"
    PIE = "pie"
    TABLE = "table"
    PIVOT = "pivot"
    TEXT = "text"


class GridPosition(_Strict):
    x: Annotated[int, Field(ge=0, lt=GRID_COLUMNS)] = 0
    y: Annotated[int, Field(ge=0, le=10_000)] = 0
    w: Annotated[int, Field(ge=1, le=GRID_COLUMNS)] = 4
    h: Annotated[int, Field(ge=1, le=100)] = 4

    @model_validator(mode="after")
    def _inside(self) -> Self:
        if self.x + self.w > GRID_COLUMNS:
            raise ValueError(f"El componente se sale de la rejilla de {GRID_COLUMNS} columnas")
        return self


class Measure(_Strict):
    func: AggregateFunc
    column: ColumnName | None = Field(default=None, description="Sin columna: count(*).")
    label: Label | None = None
    format: Format | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.column is None and self.func != AggregateFunc.COUNT:
            raise ValueError(f"La medida {self.func} necesita columna")
        return self


class ComponentData(_Strict):
    """Consulta del componente sobre su dataset.

    Con medidas, el resultado son las dimensiones seguidas de las medidas (``m0``, ``m1``…)
    agrupadas; sin medidas (solo en tablas), las columnas tal cual.
    """

    dataset_id: int
    dimensions: Annotated[list[ColumnName], Field(max_length=5)] = []
    measures: Annotated[list[Measure], Field(max_length=10)] = []
    columns: Annotated[list[ColumnName], Field(max_length=100)] = Field(
        default=[], description="Columnas de una tabla sin agrupar (por defecto, todas)."
    )
    filters: Annotated[list[Filter], Field(max_length=20)] = Field(
        default=[], description="Filtros fijos del componente."
    )
    sort: Annotated[list[Order], Field(max_length=5)] = Field(
        default=[], description="Por dimensiones, columnas o medidas (`m0`, `m1`…)."
    )
    limit: Annotated[int, Field(ge=1, le=10_000)] = 1000


class Component(_Strict):
    id: ItemId
    type: ComponentType
    title: Label | None = None
    position: GridPosition = GridPosition()
    data: ComponentData | None = None
    text: Annotated[str, Field(max_length=MAX_TEXT)] | None = Field(
        default=None, description="Texto en Markdown (componentes `text`)."
    )
    options: dict[str, Any] = Field(
        default={},
        description="Opciones de presentación del tipo (apilado, donut, formato, colores…).",
    )

    @model_validator(mode="after")
    def _check(self) -> Self:
        name = self.title or self.id
        if self.type == ComponentType.TEXT:
            if self.data is not None:
                raise ValueError(f"El texto «{name}» no lleva datos")
            return self
        if self.data is None:
            raise ValueError(f"El componente «{name}» necesita datos")
        dims, measures = self.data.dimensions, self.data.measures
        if self.type != ComponentType.TABLE and not measures:
            raise ValueError(f"El componente «{name}» necesita al menos una medida")
        if self.type == ComponentType.KPI and len(dims) > 1:
            raise ValueError(f"El KPI «{name}» admite como mucho una dimensión (la tendencia)")
        if self.type == ComponentType.PIE and len(dims) != 1:
            raise ValueError(f"La tarta «{name}» necesita exactamente una dimensión")
        if self.type in {ComponentType.LINE, ComponentType.BAR, ComponentType.AREA} and not (
            1 <= len(dims) <= 2  # noqa: PLR2004 (eje y, opcionalmente, serie)
        ):
            raise ValueError(f"El gráfico «{name}» necesita una o dos dimensiones")
        if self.type == ComponentType.PIVOT and len(dims) < 2:  # noqa: PLR2004
            raise ValueError(f"La tabla dinámica «{name}» necesita filas y columnas")
        if self.data.columns and measures:
            raise ValueError(f"«{name}»: columnas sueltas o medidas, no ambas")
        return self


class FilterType(StrEnum):
    DATE_RANGE = "date_range"
    VALUES = "values"
    NUMBER_RANGE = "number_range"


class FilterTarget(_Strict):
    component_id: ItemId
    column: ColumnName


class ValuesSource(_Strict):
    """De dónde salen las opciones de un filtro de valores: una columna de un dataset o una
    tabla interna (valor y etiqueta)."""

    dataset_id: int | None = None
    column: ColumnName | None = None
    table_id: int | None = None
    value_column: ColumnName | None = None
    label_column: ColumnName | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.dataset_id is None) == (self.table_id is None):
            raise ValueError("Las opciones salen de un dataset o de una tabla interna")
        if self.dataset_id is not None and not self.column:
            raise ValueError("Indica la columna del dataset con los valores")
        if self.table_id is not None and not self.value_column:
            raise ValueError("Indica la columna de la tabla con los valores")
        return self


class GlobalFilter(_Strict):
    id: ItemId
    label: Label
    type: FilterType
    targets: Annotated[list[FilterTarget], Field(max_length=MAX_COMPONENTS)] = []
    source: ValuesSource | None = None
    default: Any = Field(
        default=None,
        description="Valor inicial: `{from, to}` o `{preset, n}` en fechas, lista en valores, "
        "`{min, max}` en rangos.",
    )


class DashboardSpec(_Strict):
    version: Literal[1] = SPEC_VERSION
    row_height: Annotated[int, Field(ge=20, le=200)] = 60
    components: Annotated[list[Component], Field(max_length=MAX_COMPONENTS)] = []
    filters: Annotated[list[GlobalFilter], Field(max_length=MAX_FILTERS)] = []

    @model_validator(mode="after")
    def _check(self) -> Self:
        ids = [c.id for c in self.components]
        if repeated := sorted({i for i in ids if ids.count(i) > 1}):
            raise ValueError(f"Componentes repetidos: {', '.join(repeated)}")
        filter_ids = [f.id for f in self.filters]
        if repeated := sorted({i for i in filter_ids if filter_ids.count(i) > 1}):
            raise ValueError(f"Filtros repetidos: {', '.join(repeated)}")
        with_data = {c.id for c in self.components if c.data is not None}
        for f in self.filters:
            for target in f.targets:
                if target.component_id not in with_data:
                    raise ValueError(
                        f"El filtro «{f.label}» apunta a un componente sin datos o que no existe: "
                        f"{target.component_id}"
                    )
        return self

    def component(self, component_id: str) -> Component | None:
        return next((c for c in self.components if c.id == component_id), None)

    def dataset_ids(self) -> set[int]:
        ids = {c.data.dataset_id for c in self.components if c.data is not None}
        ids |= {f.source.dataset_id for f in self.filters if f.source and f.source.dataset_id}
        return ids

    def table_ids(self) -> set[int]:
        return {f.source.table_id for f in self.filters if f.source and f.source.table_id}
