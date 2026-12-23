"""Login, logout, usuario actual y cambio de contraseña."""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

import structlog
from fastapi import APIRouter, Body, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import ErrorResponse, NotFoundError
from cuadro_mando.api.v1.schemas import Password, UserOut
from cuadro_mando.audit import (
    AuditAction,
    AuditContext,
    AuditDep,
    AuditObjectType,
    AuditResult,
    record,
)
from cuadro_mando.auth.deps import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    PendingPasswordUser,
    UserSessionDep,
    check_view_as_target,
    require,
)
from cuadro_mando.auth.errors import AuthError
from cuadro_mando.auth.ldap import LdapUnavailableError
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.auth.service import (
    authenticate,
    change_password,
    create_session,
    delete_session,
    get_user_by_username,
    normalize_username,
    resolve_session,
)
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
    context = AuditContext.of(request)
    with factory() as db:
        try:
            user = authenticate(
                db, settings.auth, body.username, body.password, ldap=request.app.state.ldap
            )
            new = create_session(
                db,
                settings.auth,
                user,
                client_ip=context.client_ip,
                user_agent=request.headers.get("user-agent"),
            )
            record(db, AuditAction.LOGIN, context, user=user, detail={"source": user.auth_source})
            db.commit()
        except (AuthError, LdapUnavailableError) as exc:
            # Se guarda el contador de intentos fallidos, el bloqueo y el evento.
            username = normalize_username(body.username)
            record(
                db,
                AuditAction.LOGIN,
                context,
                user=get_user_by_username(db, username),
                username=username,
                result=AuditResult.FAILURE,
                detail={"reason": exc.code},
            )
            db.commit()
            log.warning("login_fallido", username=username, motivo=exc.code)
            raise
        log.info("login", username=user.username)
        _set_cookies(response, settings, new.token, new.session.csrf_token)
        return MeResponse.of(user, new.session.csrf_token)


@router.post("/logout", status_code=HTTPStatus.NO_CONTENT, summary="Cerrar sesión")
def logout(
    request: Request, response: Response, db: SessionDep, settings: SettingsDep, audit: AuditDep
) -> None:
    if token := request.cookies.get(SESSION_COOKIE):
        if session := resolve_session(db, settings.auth, token):
            audit(AuditAction.LOGOUT, session.user)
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
def change_own_password(  # noqa: PLR0917 (cuerpo y dependencias)
    body: Annotated[ChangePasswordRequest, Body()],
    user: PendingPasswordUser,
    session: UserSessionDep,
    db: SessionDep,
    settings: SettingsDep,
    audit: AuditDep,
) -> None:
    change_password(
        db,
        settings.auth,
        user,
        body.current_password,
        body.new_password,
        keep_token_hash=session.token_hash,
    )
    audit(AuditAction.PASSWORD_CHANGE, user)
    log.info("password_cambiada", username=user.username)


class ViewAsRequest(BaseModel):
    user_id: int


class ViewAsResponse(BaseModel):
    user: UserOut
    permissions: list[Permission]
    """Permisos globales efectivos del usuario que se va a ver."""


@router.post(
    "/view-as",
    response_model=ViewAsResponse,
    summary="Empezar a ver la aplicación como otro usuario",
    description="Para administradores (permiso `users.manage`). Se audita. Después, las "
    "peticiones con la cabecera `X-View-As: <id>` se evalúan con los permisos y la seguridad de "
    "datos de ese usuario, en solo lectura.",
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
def start_view_as(
    body: ViewAsRequest,
    db: SessionDep,
    admin: Annotated[Principal, require(Permission.USERS_MANAGE)],
    audit: AuditDep,
) -> ViewAsResponse:
    target = db.get(User, body.user_id)
    if target is None or not target.is_active:
        raise NotFoundError("El usuario no existe o está desactivado")
    check_view_as_target(admin.user, target)
    audit(
        AuditAction.VIEW_AS,
        admin.user,
        object_type=AuditObjectType.USER,
        object_id=target.id,
        object_name=target.username,
    )
    log.info("ver_como", admin=admin.username, usuario=target.username)
    principal = Principal.of(target)
    return ViewAsResponse(
        user=UserOut.of(target),
        permissions=sorted(principal.permissions),
    )
