"""Compartir objetos (consultas, cuadros de mando…) con roles.

Quien puede editar un objeto (su propietario, un rol con ``edit`` o un superusuario) decide qué
roles lo ven, editan, ejecutan o descargan, sin necesitar ``roles.manage``. Nadie concede sobre un
objeto permisos que no tiene sobre él (ver ``set_object_grant``).
"""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep
from cuadro_mando.api.errors import ErrorResponse, ForbiddenError, NotFoundError
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.authz import object_permissions, set_object_grant
from cuadro_mando.auth.deps import CurrentPrincipal
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Principal
from cuadro_mando.db.models import ObjectGrant, Role

log = structlog.get_logger(__name__)
router = APIRouter(
    prefix="/sharing/{object_type}/{object_id}",
    tags=["compartir"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)


class RoleRef(BaseModel):
    id: int
    name: str
    description: str | None


class RoleGrant(BaseModel):
    role_id: int
    role_name: str
    permissions: list[ObjectPermission]


class Sharing(BaseModel):
    object_type: ObjectType
    object_id: int
    grants: list[RoleGrant]
    """Roles con algún permiso sobre el objeto."""
    roles: list[RoleRef]
    """Todos los roles, para elegir con quién compartir."""
    my_permissions: list[ObjectPermission]
    """Permisos de quien comparte: no puede conceder otros."""


class ShareUpdate(BaseModel):
    permissions: Annotated[list[ObjectPermission], Field(max_length=4)]


def _ordered(
    permissions: set[ObjectPermission] | frozenset[ObjectPermission],
) -> list[ObjectPermission]:
    return sorted(permissions, key=list(ObjectPermission).index)


def _ensure_editor(
    db: Session, principal: Principal, object_type: ObjectType, object_id: int
) -> frozenset[ObjectPermission]:
    granted = object_permissions(db, principal, object_type, object_id)
    if not granted:
        raise NotFoundError("El objeto no existe")
    if ObjectPermission.EDIT not in granted:
        raise ForbiddenError("Solo quien puede editar el objeto lo comparte")
    return granted


def _sharing(
    db: Session, object_type: ObjectType, object_id: int, mine: frozenset[ObjectPermission]
) -> Sharing:
    roles = list(db.scalars(select(Role).order_by(func.lower(Role.name))))
    names = {r.id: r.name for r in roles}
    by_role: dict[int, set[ObjectPermission]] = {}
    for grant in db.scalars(
        select(ObjectGrant).where(
            ObjectGrant.object_type == object_type, ObjectGrant.object_id == object_id
        )
    ):
        by_role.setdefault(grant.role_id, set()).add(ObjectPermission(grant.permission))
    return Sharing(
        object_type=object_type,
        object_id=object_id,
        grants=[
            RoleGrant(role_id=role_id, role_name=names[role_id], permissions=_ordered(perms))
            for role_id, perms in sorted(by_role.items(), key=lambda i: names[i[0]].lower())
        ],
        roles=[RoleRef(id=r.id, name=r.name, description=r.description) for r in roles],
        my_permissions=_ordered(mine),
    )


@router.get("", response_model=Sharing, summary="Con quién está compartido un objeto")
def get_sharing(
    object_type: ObjectType, object_id: int, db: SessionDep, principal: CurrentPrincipal
) -> Sharing:
    mine = _ensure_editor(db, principal, object_type, object_id)
    return _sharing(db, object_type, object_id, mine)


@router.put(
    "/roles/{role_id}",
    response_model=Sharing,
    summary="Compartir un objeto con un rol",
    description="Sustituye los permisos del rol sobre el objeto; una lista vacía deja de "
    "compartirlo.",
)
def share(  # noqa: PLR0917 (parámetros de ruta, cuerpo y dependencias)
    object_type: ObjectType,
    object_id: int,
    role_id: int,
    body: ShareUpdate,
    db: SessionDep,
    principal: CurrentPrincipal,
    audit: AuditDep,
) -> Sharing:
    mine = _ensure_editor(db, principal, object_type, object_id)
    role = db.get(Role, role_id)
    if role is None:
        raise NotFoundError("El rol no existe")
    granted = set_object_grant(
        db, principal, role, object_type, object_id, permissions=body.permissions
    )
    audit(
        AuditAction.OBJECT_SHARE,
        principal.user,
        object_type=AuditObjectType(object_type.value),
        object_id=object_id,
        detail={"role": role.name, "permissions": _ordered(granted)},
    )
    log.info(
        "objeto_compartido",
        objeto=f"{object_type}:{object_id}",
        rol=role.name,
        permisos=_ordered(granted),
        por=principal.username,
    )
    return _sharing(db, object_type, object_id, mine)
