"""Seguridad de datos: qué filas ve cada usuario de un dataset (reglas de fila).

Con ``Dataset.row_security`` activa:

- quedan **exentos** (ven todo) los superusuarios, quien puede editar la consulta (ya ve los datos
  de la fuente en la vista previa) y los usuarios con algún rol exento del dataset;
- al resto se le aplican las reglas de sus roles y las de «todos» (``role_id`` nulo). Cada grupo
  exige todas sus reglas (Y) y basta con cumplir un grupo (O): con varios roles, se ve la unión;
- sin ninguna regla que le aplique, el usuario **no ve ninguna fila** (*deny by default*). Una
  regla de atributo sin valores para el usuario tampoco deja ver nada de su grupo.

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
    DatasetRowRule,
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


def _rule_values(rule: DatasetRowRule, user: User) -> list[Any]:
    if rule.source == RowRuleSource.ATTRIBUTE:
        return user_values(user, rule.attribute or "")
    return list(rule.fixed_values or [])


def row_policy(
    db: Session,
    principal: Principal,
    dataset: Dataset,
    granted: frozenset[ObjectPermission],
) -> DataPolicy:
    """Política de datos de ``principal`` sobre ``dataset`` (con sus permisos ``granted``)."""
    if not dataset.row_security or principal.is_superuser or ObjectPermission.EDIT in granted:
        return DataPolicy()
    if principal.role_ids & exempt_role_ids(db, dataset.id):
        return DataPolicy()
    groups: dict[int | None, list[DatasetRowRule]] = defaultdict(list)
    for rule in rules(db, dataset.id):
        if rule.role_id is None or rule.role_id in principal.role_ids:
            groups[rule.role_id].append(rule)
    row_filter: list[list[Filter]] = []
    for group in groups.values():
        filters = []
        for rule in group:
            values = _rule_values(rule, principal.user)
            if not values:
                break  # el grupo no deja ver nada
            filters.append(Filter(column=rule.column_name, op=FilterOp.IN, values=values))
        else:
            row_filter.append(filters)
    return DataPolicy(row_filter=row_filter)
