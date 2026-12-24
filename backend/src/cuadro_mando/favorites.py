"""Favoritos de cada usuario y qué objetos puede ver (#121).

Se pueden marcar cuadros de mando, consultas, tablas internas y datos combinados. Marcar un
favorito no da permisos: solo se muestran los que el usuario puede ver ahora (``visible_objects``),
pero la marca se conserva por si recupera el acceso. No se audita: es una preferencia personal.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from cuadro_mando.auth.authz import accessible_object_ids
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Principal
from cuadro_mando.db.models import (
    Dashboard,
    Dataset,
    DatasetKind,
    InternalTable,
    SavedQuery,
    UserFavorite,
)

FAVORITE_TYPES: tuple[ObjectType, ...] = (
    ObjectType.DASHBOARD,
    ObjectType.QUERY,
    ObjectType.TABLE,
    ObjectType.DATASET,
)
"""Tipos que se pueden marcar, en el orden en que se muestran. De los datasets, solo los
combinados (los de las consultas y las tablas se marcan con su consulta o su tabla)."""

_MODELS: dict[ObjectType, Any] = {
    ObjectType.DASHBOARD: Dashboard,
    ObjectType.QUERY: SavedQuery,
    ObjectType.TABLE: InternalTable,
    ObjectType.DATASET: Dataset,
}


@dataclass(frozen=True, slots=True)
class VisibleObject:
    object_type: ObjectType
    object_id: int
    name: str
    description: str | None


def visible_objects(
    db: Session, principal: Principal, object_type: ObjectType, ids: Iterable[int]
) -> dict[int, VisibleObject]:
    """De ``ids``, los objetos que existen y el usuario puede ver, por id.

    Igual que en los listados: un cuadro sin publicar solo lo ve quien lo edita, y de los
    datasets solo cuentan los combinados.
    """
    wanted = set(ids)
    if not wanted:
        return {}
    allowed = accessible_object_ids(db, principal, object_type, ObjectPermission.VIEW)
    if allowed is not None:
        wanted &= allowed
        if not wanted:
            return {}
    model = _MODELS[object_type]
    stmt = select(model).where(model.id.in_(sorted(wanted)))
    if object_type == ObjectType.DATASET:
        stmt = stmt.where(Dataset.kind == DatasetKind.COMBINED)
    rows = list(db.scalars(stmt))
    if object_type == ObjectType.DASHBOARD and any(r.published_spec is None for r in rows):
        editable = accessible_object_ids(db, principal, object_type, ObjectPermission.EDIT)
        rows = [
            r for r in rows if r.published_spec is not None or editable is None or r.id in editable
        ]
    return {r.id: VisibleObject(object_type, r.id, r.name, r.description) for r in rows}


@dataclass(frozen=True, slots=True)
class Favorite:
    object: VisibleObject
    created_at: dt.datetime


def list_favorites(db: Session, principal: Principal) -> list[Favorite]:
    """Favoritos que el usuario puede ver, por tipo (``FAVORITE_TYPES``) y nombre."""
    marks = db.execute(
        select(UserFavorite.object_type, UserFavorite.object_id, UserFavorite.created_at).where(
            UserFavorite.user_id == principal.user.id
        )
    ).all()
    result: list[Favorite] = []
    for object_type in FAVORITE_TYPES:
        dates = {m.object_id: m.created_at for m in marks if m.object_type == object_type}
        objects = visible_objects(db, principal, object_type, dates)
        result.extend(
            Favorite(obj, dates[obj.object_id])
            for obj in sorted(objects.values(), key=lambda o: o.name.lower())
        )
    return result


def add_favorite(db: Session, user_id: int, object_type: ObjectType, object_id: int) -> None:
    """Marca un favorito; si ya lo era, no hace nada. El llamante comprueba que lo ve."""
    if db.get(UserFavorite, (user_id, str(object_type), object_id)) is None:
        db.add(UserFavorite(user_id=user_id, object_type=object_type, object_id=object_id))
        db.flush()


def remove_favorite(db: Session, user_id: int, object_type: ObjectType, object_id: int) -> None:
    db.execute(
        delete(UserFavorite).where(
            UserFavorite.user_id == user_id,
            UserFavorite.object_type == object_type,
            UserFavorite.object_id == object_id,
        )
    )
