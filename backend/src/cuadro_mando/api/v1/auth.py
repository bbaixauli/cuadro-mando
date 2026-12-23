"""Login, logout, usuario actual y cambio de contraseña."""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

import structlog
from fastapi import APIRouter, Body, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import ErrorResponse
from cuadro_mando.api.v1.schemas import Password, UserOut
from cuadro_mando.auth.deps import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    PendingPasswordUser,
    UserSessionDep,
)
from cuadro_mando.auth.errors import AuthError
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.auth.service import authenticate, change_password, create_session, delete_session
from cuadro_mando.config import Settings
from cuadro_mando.db.models import User

log = structlog.get_logger(__name__)
router = APIRouter(prefix="/auth", tags=["autenticación"])


class LoginRequest(BaseModel):
    # Sin patrón: el nombre se normaliza (espacios, mayúsculas) antes de buscarlo.
    username: Annotated[str, Field(min_length=1, max_length=100)]
    password: Annotated[str, Password]


class MeResponse(BaseModel):
    user: UserOut
    csrf_token: str
    permissions: list[Permission]
    """Permisos globales efectivos (todos si es superusuario)."""

    @classmethod
    def of(cls, user: User, csrf_token: str) -> MeResponse:
        return cls(
            user=UserOut.of(user),
            csrf_token=csrf_token,
            permissions=sorted(Principal.of(user).permissions),
        )


class ChangePasswordRequest(BaseModel):
    current_password: Annotated[str, Password]
    new_password: Annotated[str, Password]


def _set_cookies(response: Response, settings: Settings, token: str, csrf: str) -> None:
    max_age = settings.auth.session_max_hours * 3600
    common = {"max_age": max_age, "secure": settings.cookie_secure, "samesite": "lax", "path": "/"}
    response.set_cookie(SESSION_COOKIE, token, httponly=True, **common)  # type: ignore[arg-type]
    # Legible por el frontend para enviarla en la cabecera X-CSRF-Token (doble envío).
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, **common)  # type: ignore[arg-type]


def _clear_cookies(response: Response, settings: Settings) -> None:
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(name, path="/", secure=settings.cookie_secure, samesite="lax")


@router.post(
    "/login",
    response_model=MeResponse,
    summary="Iniciar sesión",
    responses={401: {"model": ErrorResponse}},
)
def login(
    request: Request, response: Response, body: LoginRequest, settings: SettingsDep
) -> MeResponse:
    factory: sessionmaker[Session] = request.app.state.session_factory
    with factory() as db:
        try:
            user = authenticate(
                db, settings.auth, body.username, body.password, ldap=request.app.state.ldap
            )
            new = create_session(
                db,
                settings.auth,
                user,
                client_ip=request.client.host if request.client else None,
                user_agent=request.headers.get("user-agent"),
            )
            db.commit()
        except AuthError as exc:
            db.commit()  # guarda el contador de intentos fallidos y el bloqueo
            log.warning("login_fallido", username=body.username.lower(), motivo=exc.code)
            raise
        log.info("login", username=user.username)
        _set_cookies(response, settings, new.token, new.session.csrf_token)
        return MeResponse.of(user, new.session.csrf_token)


@router.post("/logout", status_code=HTTPStatus.NO_CONTENT, summary="Cerrar sesión")
def logout(request: Request, response: Response, db: SessionDep, settings: SettingsDep) -> None:
    if token := request.cookies.get(SESSION_COOKIE):
        delete_session(db, token)
    _clear_cookies(response, settings)


@router.get(
    "/me",
    response_model=MeResponse,
    summary="Usuario actual",
    responses={401: {"model": ErrorResponse}},
)
def me(session: UserSessionDep) -> MeResponse:
    return MeResponse.of(session.user, session.csrf_token)


@router.post(
    "/password",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Cambiar la propia contraseña",
    description="Cierra el resto de sesiones del usuario.",
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def change_own_password(
    body: Annotated[ChangePasswordRequest, Body()],
    user: PendingPasswordUser,
    session: UserSessionDep,
    db: SessionDep,
    settings: SettingsDep,
) -> None:
    change_password(
        db,
        settings.auth,
        user,
        body.current_password,
        body.new_password,
        keep_token_hash=session.token_hash,
    )
    log.info("password_cambiada", username=user.username)
