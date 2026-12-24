"""Datasets combinados: cruces (joins) en DuckDB de datasets de distintas fuentes.

Un dataset combinado no se materializa: se define sobre otros datasets (de consultas o tablas
internas) y cada lectura los cruza al momento sobre su último snapshot. Así la **seguridad de cada
dataset se conserva**: antes del cruce, a cada componente se le aplica la seguridad de fila del
usuario que lee, y las reglas de agregación de los componentes pasan al resultado
(``combined_policy``).

La definición (``CombinedDefinition``) tiene:

- ``sources``: el primero es la base; cada uno de los siguientes se une (``inner`` o ``left``) por
  igualdad de columnas con alguno de los anteriores;
- ``columns``: las columnas del resultado, cada una de un componente y con un nombre único.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Self

import duckdb
import pyarrow as pa
import pyarrow.dataset as pads
from pydantic import BaseModel, Field, field_validator, model_validator

from cuadro_mando.datasets.query import (
    DataPolicy,
    DatasetQueryError,
    _Builder,
    quote,
    row_filter_sql,
)
from cuadro_mando.queries.service import column_type

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from cuadro_mando.db.models import Dataset

MAX_SOURCES = 6
ALIAS_RE = re.compile(r"^[a-z][a-z0-9_]{0,29}$")


class JoinType(StrEnum):
    INNER = "inner"
    """Solo las filas con pareja en los dos lados."""
    LEFT = "left"
    """Todas las filas de los anteriores; vacías las columnas de este si no hay pareja."""


class JoinCondition(BaseModel):
    source: str = Field(description="Alias de un componente anterior.")
    column: str = Field(description="Columna de ese componente.")
    other_column: str = Field(description="Columna de este componente que debe ser igual.")


class CombinedSourceDef(BaseModel):
    alias: str = Field(description="Nombre corto del componente (minúsculas, números y _).")
    dataset_id: int
    join: JoinType | None = Field(default=None, description="Vacío en el primero (la base).")
    on: list[JoinCondition] = Field(default_factory=list)

    @field_validator("alias")
    @classmethod
    def _alias(cls, value: str) -> str:
        if not ALIAS_RE.match(value):
            raise ValueError("El alias debe empezar por letra y tener minúsculas, números o _")
        return value


class OutputColumn(BaseModel):
    source: str = Field(description="Alias del componente.")
    column: str = Field(description="Columna del componente.")
    name: str = Field(min_length=1, max_length=128, description="Nombre en el resultado.")


class CombinedDefinition(BaseModel):
    sources: list[CombinedSourceDef] = Field(min_length=2, max_length=MAX_SOURCES)
    columns: list[OutputColumn] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _check(self) -> Self:
        seen: set[str] = set()
        for i, source in enumerate(self.sources):
            if source.alias in seen:
                raise ValueError(f"El alias «{source.alias}» está repetido")
            if i == 0 and (source.join or source.on):
                raise ValueError("El primer componente es la base: no se une con nada")
            if i > 0:
                if source.join is None or not source.on:
                    raise ValueError(
                        f"Indica cómo se une «{source.alias}» (tipo y columnas iguales)"
                    )
                for cond in source.on:
                    if cond.source not in seen:
                        raise ValueError(
                            f"«{source.alias}» solo puede unirse con componentes anteriores"
                        )
            seen.add(source.alias)
        names = [c.name.lower() for c in self.columns]
        if len(set(names)) != len(names):
            raise ValueError("Hay columnas del resultado con el mismo nombre")
        for column in self.columns:
            if column.source not in seen:
                raise ValueError(f"La columna «{column.name}» es de un componente que no existe")
        return self

    def dataset_ids(self) -> list[int]:
        return [s.dataset_id for s in self.sources]


@dataclass
class Component:
    """Un componente listo para cruzar: su snapshot y la política del usuario sobre él."""

    alias: str
    dataset_id: int
    dataset_name: str
    source: pads.Dataset
    policy: DataPolicy
    snapshot_id: int


@dataclass
class CombinedSource:
    """Origen de una consulta sobre un dataset combinado (ver ``datasets.query.run``)."""

    definition: CombinedDefinition
    components: list[Component]
    schema: pa.Schema = field(init=False)

    def __post_init__(self) -> None:
        by_alias = {c.alias: c for c in self.components}
        fields = []
        for out in self.definition.columns:
            component = by_alias[out.source]
            if out.column not in component.source.schema.names:
                raise DatasetQueryError(
                    f"La columna «{out.column}» ya no existe en «{component.dataset_name}»"
                )
            fields.append(pa.field(out.name, component.source.schema.field(out.column).type))
        self.schema = pa.schema(fields)

    def register(self, con: duckdb.DuckDBPyConnection) -> None:
        for i, component in enumerate(self.components):
            con.register(f"c{i}", component.source)

    def from_sql(self, params: list[Any]) -> str:
        """``FROM`` con el cruce; añade a ``params`` los valores de la seguridad de fila."""
        index = {c.alias: i for i, c in enumerate(self.components)}
        parts = []
        for i, (source, component) in enumerate(
            zip(self.definition.sources, self.components, strict=True)
        ):
            b = _Builder(component.source.schema, params)
            condition = row_filter_sql(b, component.policy.row_filter)
            where = f" WHERE {condition}" if condition else ""
            table = f"(SELECT * FROM c{i}{where}) AS t{i}"
            if i == 0:
                parts.append(table)
                continue
            ons = []
            for cond in source.on:
                left = self.components[index[cond.source]]
                ons.append(
                    _equal(
                        f"t{index[cond.source]}",
                        left,
                        cond.column,
                        f"t{i}",
                        component,
                        cond.other_column,
                    )
                )
            kind = "LEFT JOIN" if source.join == JoinType.LEFT else "JOIN"
            parts.append(f"{kind} {table} ON {' AND '.join(ons)}")
        select = ", ".join(
            f"t{index[c.source]}.{quote(c.column)} AS {quote(c.name)}"
            for c in self.definition.columns
        )
        return f"(SELECT {select} FROM {' '.join(parts)}) AS src"

    def to_json(self) -> dict[str, Any]:
        """Lo necesario para repetir la lectura más tarde (exportaciones asíncronas)."""
        return {
            "definition": self.definition.model_dump(mode="json"),
            "components": [
                {"alias": c.alias, "snapshot_id": c.snapshot_id, "policy": c.policy.to_json()}
                for c in self.components
            ],
        }


def _column(component: Component, name: str) -> pa.DataType:
    if name not in component.source.schema.names:
        raise DatasetQueryError(f"La columna «{name}» ya no existe en «{component.dataset_name}»")
    return component.source.schema.field(name).type


def _equal(  # noqa: PLR0917 (los dos lados de la igualdad)
    left_table: str,
    left: Component,
    left_column: str,
    right_table: str,
    right: Component,
    right_column: str,
) -> str:
    """Igualdad del cruce; si los tipos lógicos difieren, se comparan como texto."""
    left_type = column_type(_column(left, left_column))
    right_type = column_type(_column(right, right_column))
    lhs = f"{left_table}.{quote(left_column)}"
    rhs = f"{right_table}.{quote(right_column)}"
    if left_type != right_type:
        lhs, rhs = f"CAST({lhs} AS VARCHAR)", f"CAST({rhs} AS VARCHAR)"
    return f"{lhs} = {rhs}"


def combined_policy(definition: CombinedDefinition, policies: Sequence[DataPolicy]) -> DataPolicy:
    """Política del resultado a partir de las de los componentes (la seguridad de fila ya se
    aplica en cada uno).

    Si algún componente exige agregación, el resultado también, agrupando solo por las columnas
    que ese componente permite (y por las de otros componentes que también la exigen y las
    permiten); las de componentes sin esa restricción no, porque permitirían aislar filas. El
    tamaño mínimo de grupo es el mayor de los componentes.
    """
    restricted = {
        s.alias: p
        for s, p in zip(definition.sources, policies, strict=True)
        if p.require_aggregation
    }
    if not restricted:
        return DataPolicy()
    allowed = frozenset(
        c.name
        for c in definition.columns
        if c.source in restricted and c.column in (restricted[c.source].allowed_group_by or ())
    )
    sizes = [p.min_group_size for p in restricted.values() if p.min_group_size]
    return DataPolicy(
        require_aggregation=True,
        allowed_group_by=allowed,
        min_group_size=max(sizes) if sizes else None,
    )


def datasets_using(db: Session, dataset_id: int) -> list[Dataset]:
    """Datasets combinados que cruzan ``dataset_id`` (impiden borrar su consulta o tabla)."""
    from sqlalchemy import select  # noqa: PLC0415 (evita el ciclo con los modelos)

    from cuadro_mando.db.models import Dataset, DatasetKind  # noqa: PLC0415

    combined = db.scalars(select(Dataset).where(Dataset.kind == DatasetKind.COMBINED))
    return [
        d
        for d in combined
        if d.definition
        and dataset_id in CombinedDefinition.model_validate(d.definition).dataset_ids()
    ]


def combined_from_json(db: Session, storage: Any, data: dict[str, Any]) -> CombinedSource:
    """Repite un cruce guardado con ``CombinedSource.to_json`` (exportaciones asíncronas): los
    mismos snapshots y las mismas políticas que cuando se pidió."""
    from cuadro_mando.db.models import DatasetSnapshot  # noqa: PLC0415 (evita el ciclo)

    definition = CombinedDefinition.model_validate(data["definition"])
    components = []
    for item in data["components"]:
        snapshot = db.get(DatasetSnapshot, item["snapshot_id"])
        if snapshot is None or not snapshot.path:
            raise FileNotFoundError(f"El snapshot de «{item['alias']}» ya no existe")
        components.append(
            Component(
                alias=item["alias"],
                dataset_id=snapshot.dataset_id,
                dataset_name=item["alias"],
                source=storage.dataset(snapshot.path),
                policy=DataPolicy.from_json(item["policy"]),
                snapshot_id=snapshot.id,
            )
        )
    return CombinedSource(definition, components)


def ensure_not_combined(db: Session, dataset_id: int | None) -> None:
    """Impide borrar el origen de un dataset que algún combinado cruza (409 ``in_use``)."""
    from cuadro_mando.api.errors import ConflictError  # noqa: PLC0415 (capa de la API)

    if dataset_id is None:
        return
    if using := datasets_using(db, dataset_id):
        names = ", ".join(f"«{d.name}»" for d in using)
        raise ConflictError(f"Sus datos los cruzan datasets combinados: {names}", code="in_use")
