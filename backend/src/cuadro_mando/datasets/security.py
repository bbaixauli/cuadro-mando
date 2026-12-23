"""Seguridad de datos: qué filas ve cada usuario de un dataset (reglas de fila).

Con ``Dataset.row_security`` activa:

- quedan **exentos** (ven todo) los superusuarios, quien puede editar la consulta (ya ve los datos
  de la fuente en la vista previa) y los usuarios con algún rol exento del dataset;
- al resto se le aplican las reglas de sus roles y las de «todos» (``role_id`` nulo). Cada grupo
  exige todas sus reglas (Y) y basta con cumplir un grupo (O): con varios roles, se ve la unión;
- sin ninguna regla que le aplique, el usuario **no ve ninguna fila** (*deny by default*). Una
  regla de atributo (o de tabla de mapeo) sin valores para el usuario tampoco deja ver nada de su
  grupo.

**Reglas de agregación** (``DatasetAggRule``, por rol o para todos): quien está sujeto a alguna
solo consulta datos agregados, agrupando y filtrando por la unión de las columnas permitidas en sus
reglas y, si se indica, sin grupos de menos filas que el menor ``min_group_size``. No dependen de
``row_security`` y tienen las mismas exenciones.

La política resultante (``DataPolicy``) la aplica ``datasets.query`` en todas las vías: consultas
del visor, descargas (también las asíncronas, que guardan la política al pedirse) y la API.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.auth.permissions import ObjectPermission, Principal
from cuadro_mando.datasets.query import DataPolicy, Filter, FilterOp
from cuadro_mando.db.models import (
    Dataset,
    DatasetAggRule,
    DatasetRowRule,
    InternalTableRow,
    RowRuleSource,
    User,
    dataset_row_exempt,
)

BUILTIN_ATTRIBUTES = ("username", "email", "display_name")
"""Atributos de cualquier usuario; el resto sale de ``User.attributes`` (LDAP o locales)."""


def user_values(user: User, attribute: str) -> list[str]:
    """Valores de un atributo del usuario (sin distinguir mayúsculas en el nombre)."""
    name = attribute.strip()
    if name in BUILTIN_ATTRIBUTES:
        value = getattr(user, name)
        return [value] if value else []
    for key, values in (user.attributes or {}).items():
        if key.lower() == name.lower():
            return [v for v in values if v not in (None, "")]
    return []


def exempt_role_ids(db: Session, dataset_id: int) -> set[int]:
    return set(
        db.scalars(
            select(dataset_row_exempt.c.role_id).where(
                dataset_row_exempt.c.dataset_id == dataset_id
            )
        )
    )


def rules(db: Session, dataset_id: int) -> list[DatasetRowRule]:
    return list(
        db.scalars(
            select(DatasetRowRule)
            .where(DatasetRowRule.dataset_id == dataset_id)
            .order_by(DatasetRowRule.position, DatasetRowRule.id)
        )
    )


def _rule_values(db: Session, rule: DatasetRowRule, user: User) -> list[Any]:
    if rule.source == RowRuleSource.ATTRIBUTE:
        return user_values(user, rule.attribute or "")
    if rule.source == RowRuleSource.TABLE:
        return table_values(db, rule, user)
    return list(rule.fixed_values or [])


def table_values(db: Session, rule: DatasetRowRule, user: User) -> list[Any]:
    """Valores de la tabla de mapeo para el usuario: los de ``table_value_column`` en las filas
    cuya ``table_match_column`` coincide (sin distinguir mayúsculas) con su atributo."""
    if rule.table_id is None or not rule.table_match_column or not rule.table_value_column:
        return []
    wanted = {str(v).casefold() for v in user_values(user, rule.attribute or "username")}
    if not wanted:
        return []
    values: list[Any] = []
    for data in db.scalars(
        select(InternalTableRow.data).where(InternalTableRow.table_id == rule.table_id)
    ):
        match = data.get(rule.table_match_column)
        value = data.get(rule.table_value_column)
        matches = match is not None and str(match).casefold() in wanted
        if matches and value is not None and value not in values:
            values.append(value)
    return values


def agg_rules(db: Session, dataset_id: int) -> list[DatasetAggRule]:
    return list(
        db.scalars(
            select(DatasetAggRule)
            .where(DatasetAggRule.dataset_id == dataset_id)
            .order_by(DatasetAggRule.id)
        )
    )


def data_policy(
    db: Session,
    principal: Principal,
    dataset: Dataset,
    granted: frozenset[ObjectPermission],
) -> DataPolicy:
    """Política de datos de ``principal`` sobre ``dataset`` (con sus permisos ``granted``)."""
    if principal.is_superuser or ObjectPermission.EDIT in granted:
        return DataPolicy()
    if principal.role_ids & exempt_role_ids(db, dataset.id):
        return DataPolicy()
    applicable = [
        r for r in agg_rules(db, dataset.id) if r.role_id is None or r.role_id in principal.role_ids
    ]
    aggregation: dict[str, Any] = {}
    if applicable:
        # Lo más permisivo de sus reglas: unión de columnas y el menor mínimo (ninguno si
        # alguna regla no lo tiene).
        sizes = [r.min_group_size for r in applicable]
        aggregation = {
            "require_aggregation": True,
            "allowed_group_by": frozenset(c for r in applicable for c in r.group_by),
            "min_group_size": None if None in sizes else min(s for s in sizes if s),
        }
    if not dataset.row_security:
        return DataPolicy(**aggregation)
    return DataPolicy(row_filter=_row_filter(db, principal, dataset), **aggregation)


def _row_filter(db: Session, principal: Principal, dataset: Dataset) -> list[list[Filter]]:
    groups: dict[int | None, list[DatasetRowRule]] = defaultdict(list)
    for rule in rules(db, dataset.id):
        if rule.role_id is None or rule.role_id in principal.role_ids:
            groups[rule.role_id].append(rule)
    row_filter: list[list[Filter]] = []
    for group in groups.values():
        filters = []
        for rule in group:
            values = _rule_values(db, rule, principal.user)
            if not values:
                break  # el grupo no deja ver nada
            filters.append(Filter(column=rule.column_name, op=FilterOp.IN, values=values))
        else:
            row_filter.append(filters)
    return row_filter
