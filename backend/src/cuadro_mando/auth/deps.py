"""Dependencias de FastAPI: usuario autenticado, CSRF y superusuario."""

from __future__ import annotations

import secrets
from typing import Annotated

import structlog
from fastapi import Depends, Request

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import ForbiddenError
from cuadro_mando.auth.errors import CsrfError, NotAuthenticatedError, PasswordChangeRequiredError
from cuadro_mando.auth.service import resolve_session
from cuadro_mando.db.models import User, UserSession

SESSION_COOKIE = "cm_session"
CSRF_COOKIE = "cm_csrf"
CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_user_session(request: Request, db: SessionDep, settings: SettingsDep) -> UserSession:
    """Sesión de la cookie; en métodos que modifican exige la cabecera CSRF de la sesión."""
    token = request.cookies.get(SESSION_COOKIE)
    session = resolve_session(db, settings.auth, token) if token else None
    if session is None:
        raise NotAuthenticatedError
    if request.method not in SAFE_METHODS:
        header = request.headers.get(CSRF_HEADER, "")
        if not secrets.compare_digest(header, session.csrf_token):
            raise CsrfError
    request.state.user_session = session
    structlog.contextvars.bind_contextvars(user=session.user.username)
    return session


UserSessionDep = Annotated[UserSession, Depends(get_user_session)]


def get_user_allowing_password_change(session: UserSessionDep) -> User:
    """Usuario autenticado aunque tenga pendiente el cambio de contraseña."""
    return session.user


def get_current_user(user: Annotated[User, Depends(get_user_allowing_password_change)]) -> User:
    if user.must_change_password:
        raise PasswordChangeRequiredError
    return user


def get_superuser(user: Annotated[User, Depends(get_current_user)]) -> User:
    if not user.is_superuser:
        raise ForbiddenError("No tienes permiso para esta operación")
    return user


PendingPasswordUser = Annotated[User, Depends(get_user_allowing_password_change)]
CurrentUser = Annotated[User, Depends(get_current_user)]
SuperUser = Annotated[User, Depends(get_superuser)]
