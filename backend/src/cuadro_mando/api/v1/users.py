"""Administración de usuarios (por ahora solo superusuarios; RBAC en #9)."""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

import structlog
from fastapi import APIRouter, Query
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, or_, select

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import ConflictError, ErrorResponse, NotFoundError
from cuadro_mando.api.v1.schemas import DisplayName, Page, Password, Username, UserOut
from cuadro_mando.auth.deps import SuperUser
from cuadro_mando.auth.service import (
    create_local_user,
    delete_user_sessions,
    reset_password,
    unlock,
)
from cuadro_mando.db.models import User

log = structlog.get_logger(__name__)
router = APIRouter(
    prefix="/users",
    tags=["usuarios"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)


class UserCreate(BaseModel):
    username: Annotated[str, Username]
    display_name: Annotated[str, DisplayName]
    email: EmailStr | None = None
    password: Annotated[str, Password]
    is_superuser: bool = False
    must_change_password: bool = True


class UserUpdate(BaseModel):
    display_name: Annotated[str, DisplayName] | None = None
    email: EmailStr | None = None
    is_active: bool | None = None
    is_superuser: bool | None = None


class PasswordReset(BaseModel):
    password: Annotated[str, Password]
    must_change_password: bool = True


def _get(db: SessionDep, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError("El usuario no existe")
    return user


@router.get("", response_model=Page[UserOut], summary="Listar usuarios")
def list_users(
    db: SessionDep,
    _: SuperUser,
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
    body: UserCreate, db: SessionDep, settings: SettingsDep, admin: SuperUser
) -> UserOut:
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
    log.info("usuario_creado", username=user.username, por=admin.username)
    return UserOut.of(user)


@router.get("/{user_id}", response_model=UserOut, summary="Obtener un usuario")
def get_user(user_id: int, db: SessionDep, _: SuperUser) -> UserOut:
    return UserOut.of(_get(db, user_id))


@router.patch("/{user_id}", response_model=UserOut, summary="Modificar un usuario")
def update_user(user_id: int, body: UserUpdate, db: SessionDep, admin: SuperUser) -> UserOut:
    user = _get(db, user_id)
    changes = body.model_dump(exclude_unset=True)
    if user.id == admin.id and (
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
def set_user_password(
    user_id: int, body: PasswordReset, db: SessionDep, settings: SettingsDep, admin: SuperUser
) -> None:
    user = _get(db, user_id)
    if user.auth_source != "local":
        raise ConflictError("Solo los usuarios locales tienen contraseña propia")
    reset_password(db, settings.auth, user, body.password, must_change=body.must_change_password)
    log.info("password_establecida", username=user.username, por=admin.username)


@router.post(
    "/{user_id}/unlock",
    response_model=UserOut,
    summary="Desbloquear un usuario",
)
def unlock_user(user_id: int, db: SessionDep, admin: SuperUser) -> UserOut:
    user = _get(db, user_id)
    unlock(user)
    log.info("usuario_desbloqueado", username=user.username, por=admin.username)
    return UserOut.of(user)
