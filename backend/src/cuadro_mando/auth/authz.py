"""Autorización con datos de la BBDD: permisos por objeto y gestión de roles."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from cuadro_mando.api.errors import ConflictError, ForbiddenError
from cuadro_mando.auth.permissions import (
    ALL_OBJECT_PERMISSIONS,
    OBJECT_IMPLIES,
    ObjectPermission,
    ObjectType,
    Permission,
    Principal,
    expand,
)
from cuadro_mando.db.models import (
    Dashboard,
    Dataset,
    HomeFeatured,
    InternalTable,
    ObjectGrant,
    Role,
    SavedQuery,
    UserFavorite,
)

OWNED_MODELS: dict[ObjectType, Any] = {
    ObjectType.QUERY: SavedQuery,
    ObjectType.DATASET: Dataset,
    ObjectType.TABLE: InternalTable,
    ObjectType.DASHBOARD: Dashboard,
}
"""Modelo de cada tipo de objeto con propietario (columna ``owner_id``)."""

SYSTEM_MODELS: dict[ObjectType, Any] = {
    ObjectType.DATASET: Dataset,
    ObjectType.DASHBOARD: Dashboard,
}
"""Tipos con objetos del sistema (columna ``system_key``): el dataset de auditoría y el cuadro de
uso. Los ven quienes tienen ``audit.view``, además de aquellos con quienes se compartan."""
SYSTEM_PERMISSIONS = expand([ObjectPermission.DOWNLOAD])


def _system_ids(db: Session, principal: Principal, object_type: ObjectType) -> set[int]:
    model = SYSTEM_MODELS.get(object_type)
    if model is None or not principal.has(Permission.AUDIT_VIEW):
        return set()
    return set(db.scalars(select(model.id).where(model.system_key.is_not(None))))


def _implying(wanted: ObjectPermission) -> set[str]:
    """Permisos concedidos que dan ``wanted``: él mismo y los que lo implican."""
    return {wanted} | {p for p, implied in OBJECT_IMPLIES.items() if wanted in implied}


def object_permissions(
    db: Session, principal: Principal, object_type: ObjectType, object_id: int
) -> frozenset[ObjectPermission]:
    """Permisos efectivos del usuario sobre un objeto.

    El superusuario y el propietario tienen todos; si el objeto no existe, ninguno.
    """
    if principal.is_superuser:
        return ALL_OBJECT_PERMISSIONS
    model = OWNED_MODELS.get(object_type)
    if model is not None:
        row = db.execute(select(model.owner_id).where(model.id == object_id)).first()
        if row is None:
            return frozenset()  # no existe
        if row.owner_id == principal.user.id:
            return ALL_OBJECT_PERMISSIONS
    system = (
        SYSTEM_PERMISSIONS
        if object_id in _system_ids(db, principal, object_type)
        else frozenset[ObjectPermission]()
    )
    if not principal.role_ids:
        return system
    granted = db.scalars(
        select(ObjectGrant.permission).where(
            ObjectGrant.role_id.in_(principal.role_ids),
            ObjectGrant.object_type == object_type,
            ObjectGrant.object_id == object_id,
        )
    )
    return expand(granted) | system


def accessible_object_ids(
    db: Session, principal: Principal, object_type: ObjectType, wanted: ObjectPermission
) -> set[int] | None:
    """Ids de los objetos de un tipo con el permiso indicado, para filtrar listados.

    Incluye los objetos propios. ``None`` significa sin restricción (superusuario).
    """
    if principal.is_superuser:
        return None
    ids = _system_ids(db, principal, object_type) if wanted in SYSTEM_PERMISSIONS else set()
    model = OWNED_MODELS.get(object_type)
    if model is not None:
        ids.update(db.scalars(select(model.id).where(model.owner_id == principal.user.id)))
    if principal.role_ids:
        ids.update(
            db.scalars(
                select(ObjectGrant.object_id)
                .where(
                    ObjectGrant.role_id.in_(principal.role_ids),
                    ObjectGrant.object_type == object_type,
                    ObjectGrant.permission.in_(_implying(wanted)),
                )
                .distinct()
            )
        )
    return ids


def ensure_can_grant(principal: Principal, permissions: Iterable[str]) -> None:
    """Nadie concede permisos globales que no tiene."""
    if not principal.can_grant(permissions):
        raise ForbiddenError(
            "No puedes conceder permisos que no tienes", code="permission_escalation"
        )


def ensure_can_manage_role(principal: Principal, role: Role) -> None:
    """Para modificar o borrar un rol hay que tener todos sus permisos."""
    ensure_can_grant(principal, role.permissions)


def set_object_grant(
    db: Session,
    principal: Principal,
    role: Role,
    object_type: ObjectType,
    object_id: int,
    *,
    permissions: Iterable[ObjectPermission],
) -> set[ObjectPermission]:
    """Sustituye los permisos de un rol sobre un objeto (vacío los quita).

    Quien no es superusuario solo concede permisos que tiene sobre ese objeto.
    """
    wanted = set(permissions)
    if wanted and not principal.is_superuser:
        own = object_permissions(db, principal, object_type, object_id)
        if not wanted <= own:
            raise ForbiddenError(
                "No puedes conceder permisos que no tienes sobre este objeto",
                code="permission_escalation",
            )
    db.execute(
        delete(ObjectGrant).where(
            ObjectGrant.role_id == role.id,
            ObjectGrant.object_type == object_type,
            ObjectGrant.object_id == object_id,
        )
    )
    db.add_all(
        ObjectGrant(role_id=role.id, object_type=object_type, object_id=object_id, permission=p)
        for p in wanted
    )
    db.flush()
    return wanted


def delete_object_grants(db: Session, object_type: ObjectType, object_id: int) -> None:
    """Borra los permisos de todos los roles sobre un objeto, los favoritos de todos los usuarios
    y sus destacados del inicio (al borrar el objeto)."""
    db.execute(
        delete(ObjectGrant).where(
            ObjectGrant.object_type == object_type, ObjectGrant.object_id == object_id
        )
    )
    db.execute(
        delete(UserFavorite).where(
            UserFavorite.object_type == object_type, UserFavorite.object_id == object_id
        )
    )
    db.execute(
        delete(HomeFeatured).where(
            HomeFeatured.object_type == object_type, HomeFeatured.object_id == object_id
        )
    )


def ensure_role_name_free(db: Session, name: str, *, exclude_id: int | None = None) -> None:
    """Los nombres de rol son únicos sin distinguir mayúsculas; repetido ⇒ 409."""
    stmt = select(Role.id).where(func.lower(Role.name) == name.lower())
    if exclude_id is not None:
        stmt = stmt.where(Role.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise ConflictError("Ya existe un rol con ese nombre", code="role_exists")
