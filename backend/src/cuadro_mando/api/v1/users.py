"""Administración de usuarios (permiso ``users.manage``).

Quien no es superusuario no puede crear ni modificar superusuarios, ni asignar roles con permisos
que él no tiene.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

import structlog
from fastapi import APIRouter, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import (
    AppError,
    ConflictError,
    ErrorResponse,
    ForbiddenError,
    NotFoundError,
)
from cuadro_mando.api.v1.schemas import DisplayName, Page, Password, Username, UserOut
from cuadro_mando.api.v1.tokens import (
    TokenCreate,
    TokenCreated,
    TokenOut,
    audit_token,
    get_token_of,
    list_tokens_of,
    new_token_for,
)
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.authz import ensure_can_grant
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.auth.service import (
    create_local_user,
    delete_user_sessions,
    get_user_by_username,
    normalize_username,
    reset_password,
    unlock,
)
from cuadro_mando.auth.tokens import revoke_token
from cuadro_mando.db.models import AuthSource, Role, User

log = structlog.get_logger(__name__)
router = APIRouter(
    prefix="/users",
    tags=["usuarios"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)


Attributes = Annotated[
    dict[
        Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[A-Za-z][\w.-]*$")],
        Annotated[list[Annotated[str, Field(max_length=500)]], Field(max_length=200)],
    ],
    Field(max_length=50),
]


class UserCreate(BaseModel):
    username: Annotated[str, Username]
    display_name: Annotated[str, DisplayName]
    email: EmailStr | None = None
    password: Annotated[str, Password]
    is_superuser: bool = False
    must_change_password: bool = True
    role_ids: list[int] = []
    attributes: Attributes | None = None


class UserUpdate(BaseModel):
    display_name: Annotated[str, DisplayName] | None = None
    email: EmailStr | None = None
    is_active: bool | None = None
    is_superuser: bool | None = None
    role_ids: list[int] | None = None
    attributes: Attributes | None = Field(
        default=None,
        description="Atributos (p. ej. para reglas de fila); en LDAP vienen del directorio.",
    )


class ServiceAccountCreate(BaseModel):
    username: Annotated[str, Username]
    display_name: Annotated[str, DisplayName]
    email: EmailStr | None = None
    role_ids: list[int] = []


class PasswordReset(BaseModel):
    password: Annotated[str, Password]
    must_change_password: bool = True


UsersAdmin = Annotated[Principal, require(Permission.USERS_MANAGE)]


def _audit_user(
    audit: AuditDep,
    action: AuditAction,
    admin: Principal,
    user: User,
    detail: dict[str, object] | None = None,
) -> None:
    audit(
        action,
        admin.user,
        object_type=AuditObjectType.USER,
        object_id=user.id,
        object_name=user.username,
        detail=detail,
    )


def _get(db: SessionDep, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError("El usuario no existe")
    return user


def _get_manageable(db: SessionDep, user_id: int, actor: Principal) -> User:
    """Usuario que ``actor`` puede modificar: los superusuarios solo los modifica otro."""
    user = _get(db, user_id)
    if user.is_superuser and not actor.is_superuser:
        raise ForbiddenError("Solo un superusuario puede modificar a otro superusuario")
    return user


def _check_superuser_flag(actor: Principal, value: bool | None) -> None:
    if value is not None and not actor.is_superuser:
        raise ForbiddenError("Solo un superusuario puede conceder o quitar ese rol")


def _roles(
    db: SessionDep, actor: Principal, role_ids: list[int], current: list[Role]
) -> list[Role]:
    """Roles pedidos; los que se añaden deben tener solo permisos que ``actor`` tiene."""
    ids = set(role_ids)
    roles = list(db.scalars(select(Role).where(Role.id.in_(ids)))) if ids else []
    missing = ids - {r.id for r in roles}
    if missing:
        raise AppError(
            "Algún rol no existe",
            code="unknown_role",
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail={"role_ids": sorted(missing)},
        )
    current_ids = {r.id for r in current}
    ensure_can_grant(actor, {p for r in roles if r.id not in current_ids for p in r.permissions})
    return sorted(roles, key=lambda r: r.name)


@router.get("", response_model=Page[UserOut], summary="Listar usuarios")
def list_users(
    db: SessionDep,
    _: UsersAdmin,
    q: Annotated[str | None, Query(max_length=100, description="Busca en usuario y nombre")] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[UserOut]:
    stmt = select(User)
    if q:
        pattern = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(User.username).like(pattern), func.lower(User.display_name).like(pattern)
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    users = db.scalars(stmt.order_by(User.username).offset(offset).limit(limit)).all()
    return Page(items=[UserOut.of(u) for u in users], total=total, offset=offset, limit=limit)


@router.post(
    "",
    response_model=UserOut,
    status_code=HTTPStatus.CREATED,
    summary="Crear un usuario local",
    responses={409: {"model": ErrorResponse}},
)
def create_user(
    body: UserCreate, db: SessionDep, settings: SettingsDep, admin: UsersAdmin, audit: AuditDep
) -> UserOut:
    if body.is_superuser:
        _check_superuser_flag(admin, body.is_superuser)
    roles = _roles(db, admin, body.role_ids, [])
    user = create_local_user(
        db,
        settings.auth,
        username=body.username,
        display_name=body.display_name,
        email=str(body.email) if body.email else None,
        password=body.password,
        is_superuser=body.is_superuser,
        must_change_password=body.must_change_password,
    )
    user.roles = roles
    if body.attributes:
        user.attributes = body.attributes
    db.flush()
    _audit_user(
        audit,
        AuditAction.USER_CREATE,
        admin,
        user,
        {"is_superuser": user.is_superuser, "roles": [r.name for r in roles]},
    )
    log.info("usuario_creado", username=user.username, por=admin.username)
    return UserOut.of(user)


@router.get("/{user_id}", response_model=UserOut, summary="Obtener un usuario")
def get_user(user_id: int, db: SessionDep, _: UsersAdmin) -> UserOut:
    return UserOut.of(_get(db, user_id))


@router.patch("/{user_id}", response_model=UserOut, summary="Modificar un usuario")
def update_user(
    user_id: int, body: UserUpdate, db: SessionDep, admin: UsersAdmin, audit: AuditDep
) -> UserOut:
    user = _get_manageable(db, user_id, admin)
    changes = body.model_dump(exclude_unset=True)
    _check_superuser_flag(admin, changes.get("is_superuser"))
    if user.id == admin.user.id and (
        changes.get("is_active") is False or changes.get("is_superuser") is False
    ):
        raise ConflictError(
            "No puedes desactivarte ni quitarte el rol de superusuario a ti mismo",
            code="self_lockout",
        )
    if "display_name" in changes and changes["display_name"] is not None:
        user.display_name = changes["display_name"].strip()
    if "email" in changes:
        user.email = str(changes["email"]) if changes["email"] else None
    if changes.get("is_active") is not None:
        user.is_active = changes["is_active"]
        if not user.is_active:
            delete_user_sessions(db, user.id)
    if changes.get("is_superuser") is not None:
        user.is_superuser = changes["is_superuser"]
    if changes.get("attributes") is not None:
        if user.auth_source == AuthSource.LDAP:
            raise ConflictError(
                "Los atributos de un usuario LDAP vienen del directorio", code="ldap_attributes"
            )
        user.attributes = changes["attributes"] or None
    if changes.get("role_ids") is not None:
        user.roles = _roles(db, admin, changes["role_ids"], user.roles)
        changes["roles"] = [r.name for r in user.roles]
        del changes["role_ids"]
    db.flush()
    _audit_user(audit, AuditAction.USER_UPDATE, admin, user, {"changes": changes})
    log.info(
        "usuario_modificado", username=user.username, por=admin.username, cambios=list(changes)
    )
    return UserOut.of(user)


@router.post(
    "/{user_id}/password",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Establecer la contraseña de un usuario",
    description="Desbloquea la cuenta y cierra sus sesiones.",
    responses={422: {"model": ErrorResponse}},
)
def set_user_password(  # noqa: PLR0917 (parámetros de ruta, cuerpo y dependencias)
    user_id: int,
    body: PasswordReset,
    db: SessionDep,
    settings: SettingsDep,
    admin: UsersAdmin,
    audit: AuditDep,
) -> None:
    user = _get_manageable(db, user_id, admin)
    if user.auth_source != "local":
        raise ConflictError("Solo los usuarios locales tienen contraseña propia")
    reset_password(db, settings.auth, user, body.password, must_change=body.must_change_password)
    _audit_user(
        audit,
        AuditAction.USER_PASSWORD_RESET,
        admin,
        user,
        {"must_change_password": body.must_change_password},
    )
    log.info("password_establecida", username=user.username, por=admin.username)


@router.post(
    "/{user_id}/unlock",
    response_model=UserOut,
    summary="Desbloquear un usuario",
)
def unlock_user(user_id: int, db: SessionDep, admin: UsersAdmin, audit: AuditDep) -> UserOut:
    user = _get_manageable(db, user_id, admin)
    unlock(user)
    _audit_user(audit, AuditAction.USER_UNLOCK, admin, user)
    log.info("usuario_desbloqueado", username=user.username, por=admin.username)
    return UserOut.of(user)


@router.post(
    "/service-accounts",
    response_model=UserOut,
    status_code=HTTPStatus.CREATED,
    summary="Crear una cuenta de servicio",
    description="Sin contraseña ni sesiones: se usa solo con tokens de API.",
    responses={409: {"model": ErrorResponse}},
)
def create_service_account(
    body: ServiceAccountCreate, db: SessionDep, admin: UsersAdmin, audit: AuditDep
) -> UserOut:
    username = normalize_username(body.username)
    if get_user_by_username(db, username) is not None:
        raise ConflictError("Ya existe un usuario con ese nombre", code="username_taken")
    roles = _roles(db, admin, body.role_ids, [])
    user = User(
        username=username,
        display_name=body.display_name.strip(),
        email=str(body.email) if body.email else None,
        auth_source=AuthSource.SERVICE,
        is_active=True,
        is_superuser=False,
        must_change_password=False,
        failed_logins=0,
    )
    user.roles = roles
    db.add(user)
    db.flush()
    _audit_user(
        audit, AuditAction.SERVICE_ACCOUNT_CREATE, admin, user, {"roles": [r.name for r in roles]}
    )
    log.info("cuenta_de_servicio_creada", username=user.username, por=admin.username)
    return UserOut.of(user)


@router.get(
    "/{user_id}/tokens",
    response_model=list[TokenOut],
    summary="Tokens de API de un usuario",
)
def list_user_tokens(user_id: int, db: SessionDep, _: UsersAdmin) -> list[TokenOut]:
    return list_tokens_of(db, _get(db, user_id))


@router.post(
    "/{user_id}/tokens",
    response_model=TokenCreated,
    status_code=HTTPStatus.CREATED,
    summary="Crear un token para una cuenta de servicio",
    description="Solo para cuentas de servicio; hay que tener todos sus permisos. El valor del "
    "token solo se devuelve en esta respuesta.",
    responses={409: {"model": ErrorResponse}},
)
def create_user_token(  # noqa: PLR0917 (parámetros de ruta, cuerpo y dependencias)
    user_id: int,
    body: TokenCreate,
    db: SessionDep,
    settings: SettingsDep,
    admin: UsersAdmin,
    audit: AuditDep,
) -> TokenCreated:
    user = _get_manageable(db, user_id, admin)
    if user.auth_source != AuthSource.SERVICE:
        raise ConflictError(
            "Solo se crean tokens para cuentas de servicio; cada usuario crea los suyos"
        )
    # Quien obtiene el token actúa como la cuenta: no puede tener más permisos que él.
    ensure_can_grant(admin, Principal.of(user).permissions)
    return new_token_for(db, settings, user, body, admin.user, audit)


@router.delete(
    "/{user_id}/tokens/{token_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Revocar un token de un usuario",
)
def revoke_user_token(
    user_id: int, token_id: int, db: SessionDep, admin: UsersAdmin, audit: AuditDep
) -> None:
    user = _get(db, user_id)
    token = get_token_of(db, user, token_id)
    revoke_token(token)
    audit_token(audit, AuditAction.TOKEN_REVOKE, admin.user, token)
    log.info("token_revocado", username=user.username, token=token.prefix, por=admin.username)
