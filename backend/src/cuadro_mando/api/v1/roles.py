"""Roles y permisos (permiso ``roles.manage``; la lista también con ``users.manage``).

Quien no es superusuario solo concede permisos que tiene, y solo modifica o borra roles cuyos
permisos tiene todos.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

import structlog
from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from cuadro_mando.api.deps import SessionDep
from cuadro_mando.api.errors import ErrorResponse, NotFoundError
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.authz import (
    ensure_can_grant,
    ensure_can_manage_role,
    ensure_role_name_free,
    set_object_grant,
)
from cuadro_mando.auth.deps import CurrentPrincipal, require
from cuadro_mando.auth.permissions import (
    ObjectPermission,
    ObjectType,
    Permission,
    Principal,
    global_permissions,
)
from cuadro_mando.db.models import ObjectGrant, Role, user_role

log = structlog.get_logger(__name__)
router = APIRouter(
    prefix="/roles",
    tags=["roles"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)

RolesAdmin = Annotated[Principal, require(Permission.ROLES_MANAGE)]
RolesReader = Annotated[
    Principal, require(Permission.ROLES_MANAGE, Permission.USERS_MANAGE, any_of=True)
]

_OBJECT_TYPES = frozenset(t.value for t in ObjectType)

RoleName = Field(min_length=1, max_length=100)
Description = Field(max_length=500)


class _NameMixin(BaseModel):
    @field_validator("name", check_fields=False)
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("El nombre no puede estar vacío")
        return value


LdapGroups = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=500)]],
    Field(description="Grupos LDAP (DN o nombre) cuyos miembros reciben el rol al iniciar sesión."),
]


class RoleCreate(_NameMixin):
    name: Annotated[str, RoleName]
    description: Annotated[str, Description] | None = None
    permissions: list[Permission] = []
    ldap_groups: LdapGroups = []


class RoleUpdate(_NameMixin):
    name: Annotated[str, RoleName] | None = None
    description: Annotated[str, Description] | None = None
    permissions: list[Permission] | None = None
    ldap_groups: LdapGroups | None = None


class RoleOut(BaseModel):
    id: int
    name: str
    description: str | None
    permissions: list[Permission]
    ldap_groups: list[str]
    user_count: int


class ObjectGrantOut(BaseModel):
    object_type: ObjectType
    object_id: int
    permissions: list[ObjectPermission]


class RoleDetail(RoleOut):
    grants: list[ObjectGrantOut]


class GrantUpdate(BaseModel):
    permissions: list[ObjectPermission]


class Catalog(BaseModel):
    """Valores posibles de los permisos, para construir formularios."""

    permissions: list[Permission]
    object_types: list[ObjectType]
    object_permissions: list[ObjectPermission]


def _user_counts(db: SessionDep, role_ids: list[int]) -> dict[int, int]:
    if not role_ids:
        return {}
    rows = db.execute(
        select(user_role.c.role_id, func.count())
        .where(user_role.c.role_id.in_(role_ids))
        .group_by(user_role.c.role_id)
    )
    return dict(rows.all())


def _out(role: Role, user_count: int) -> RoleOut:
    return RoleOut(
        id=role.id,
        name=role.name,
        description=role.description,
        permissions=sorted(global_permissions(role.permissions)),
        ldap_groups=role.ldap_groups,
        user_count=user_count,
    )


def _detail(db: SessionDep, role: Role) -> RoleDetail:
    grants: dict[tuple[str, int], set[str]] = {}
    for grant in db.scalars(
        select(ObjectGrant)
        .where(ObjectGrant.role_id == role.id)
        .order_by(ObjectGrant.object_type, ObjectGrant.object_id)
    ):
        grants.setdefault((grant.object_type, grant.object_id), set()).add(grant.permission)
    base = _out(role, _user_counts(db, [role.id]).get(role.id, 0))
    return RoleDetail(
        **base.model_dump(),
        grants=[
            ObjectGrantOut(
                object_type=ObjectType(object_type),
                object_id=object_id,
                permissions=sorted(ObjectPermission(p) for p in perms),
            )
            for (object_type, object_id), perms in grants.items()
            if object_type in _OBJECT_TYPES
        ],
    )


def _audit_role(
    audit: AuditDep,
    action: AuditAction,
    actor: Principal,
    role: Role,
    detail: dict[str, object] | None = None,
) -> None:
    audit(
        action,
        actor.user,
        object_type=AuditObjectType.ROLE,
        object_id=role.id,
        object_name=role.name,
        detail=detail,
    )


def _get(db: SessionDep, role_id: int) -> Role:
    role = db.get(Role, role_id)
    if role is None:
        raise NotFoundError("El rol no existe")
    return role


@router.get("/catalog", response_model=Catalog, summary="Catálogo de permisos")
def catalog(_: CurrentPrincipal) -> Catalog:
    return Catalog(
        permissions=list(Permission),
        object_types=list(ObjectType),
        object_permissions=list(ObjectPermission),
    )


@router.get("", response_model=list[RoleOut], summary="Listar roles")
def list_roles(db: SessionDep, _: RolesReader) -> list[RoleOut]:
    roles = db.scalars(select(Role).order_by(Role.name)).all()
    counts = _user_counts(db, [r.id for r in roles])
    return [_out(r, counts.get(r.id, 0)) for r in roles]


@router.post(
    "",
    response_model=RoleDetail,
    status_code=HTTPStatus.CREATED,
    summary="Crear un rol",
    responses={409: {"model": ErrorResponse}},
)
def create_role(body: RoleCreate, db: SessionDep, actor: RolesAdmin, audit: AuditDep) -> RoleDetail:
    ensure_can_grant(actor, body.permissions)
    ensure_role_name_free(db, body.name)
    role = Role(name=body.name, description=body.description or None)
    role.permissions = set(body.permissions)
    role.ldap_groups = body.ldap_groups
    db.add(role)
    db.flush()
    _audit_role(
        audit,
        AuditAction.ROLE_CREATE,
        actor,
        role,
        {"permissions": sorted(role.permissions), "ldap_groups": role.ldap_groups},
    )
    log.info("rol_creado", rol=role.name, permisos=sorted(role.permissions), por=actor.username)
    return _detail(db, role)


@router.get("/{role_id}", response_model=RoleDetail, summary="Obtener un rol")
def get_role(role_id: int, db: SessionDep, _: RolesAdmin) -> RoleDetail:
    return _detail(db, _get(db, role_id))


@router.patch(
    "/{role_id}",
    response_model=RoleDetail,
    summary="Modificar un rol",
    responses={409: {"model": ErrorResponse}},
)
def update_role(
    role_id: int, body: RoleUpdate, db: SessionDep, actor: RolesAdmin, audit: AuditDep
) -> RoleDetail:
    role = _get(db, role_id)
    ensure_can_manage_role(actor, role)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name") is not None:
        ensure_role_name_free(db, changes["name"], exclude_id=role.id)
        role.name = changes["name"]
    if "description" in changes:
        role.description = changes["description"] or None
    if changes.get("permissions") is not None:
        ensure_can_grant(actor, changes["permissions"])
        role.permissions = set(changes["permissions"])
    if changes.get("ldap_groups") is not None:
        role.ldap_groups = changes["ldap_groups"]
    db.flush()
    if "permissions" in changes and changes["permissions"] is not None:
        changes["permissions"] = sorted(changes["permissions"])
    _audit_role(audit, AuditAction.ROLE_UPDATE, actor, role, {"changes": changes})
    log.info("rol_modificado", rol=role.name, cambios=list(changes), por=actor.username)
    return _detail(db, role)


@router.delete(
    "/{role_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar un rol",
    description="Se quita a los usuarios que lo tenían y se borran sus permisos sobre objetos.",
)
def delete_role(role_id: int, db: SessionDep, actor: RolesAdmin, audit: AuditDep) -> None:
    role = _get(db, role_id)
    ensure_can_manage_role(actor, role)
    _audit_role(audit, AuditAction.ROLE_DELETE, actor, role)
    db.delete(role)
    log.info("rol_borrado", rol=role.name, por=actor.username)


@router.put(
    "/{role_id}/grants/{object_type}/{object_id}",
    response_model=ObjectGrantOut,
    summary="Establecer los permisos de un rol sobre un objeto",
    description="Sustituye los permisos del rol sobre el objeto; una lista vacía los quita.",
)
def put_grant(  # noqa: PLR0917 (parámetros de ruta, cuerpo y dependencias)
    role_id: int,
    object_type: ObjectType,
    object_id: int,
    body: GrantUpdate,
    db: SessionDep,
    actor: RolesAdmin,
    audit: AuditDep,
) -> ObjectGrantOut:
    role = _get(db, role_id)
    granted = set_object_grant(
        db, actor, role, object_type, object_id, permissions=body.permissions
    )
    _audit_role(
        audit,
        AuditAction.ROLE_OBJECT_GRANT,
        actor,
        role,
        {"object": f"{object_type}:{object_id}", "permissions": sorted(granted)},
    )
    log.info(
        "permisos_objeto",
        rol=role.name,
        objeto=f"{object_type}:{object_id}",
        permisos=sorted(granted),
        por=actor.username,
    )
    return ObjectGrantOut(object_type=object_type, object_id=object_id, permissions=sorted(granted))
