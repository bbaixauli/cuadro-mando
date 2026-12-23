"""Dependencias de FastAPI: usuario autenticado, CSRF, superusuario y permisos."""

from __future__ import annotations

import re
import secrets
from typing import Annotated, Any

import structlog
from fastapi import Depends, Request

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import ForbiddenError, NotFoundError
from cuadro_mando.auth.authz import object_permissions
from cuadro_mando.auth.errors import (
    CsrfError,
    InsufficientScopeError,
    InvalidTokenError,
    NotAuthenticatedError,
    PasswordChangeRequiredError,
)
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Permission, Principal
from cuadro_mando.auth.service import resolve_session
from cuadro_mando.auth.tokens import TokenScope, resolve_token
from cuadro_mando.db.models import User, UserSession

SESSION_COOKIE = "cm_session"
CSRF_COOKIE = "cm_csrf"
CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
VIEW_AS_HEADER = "X-View-As"
VIEW_AS_POST_ALLOWED = re.compile(r"^/api/v1/datasets/\d+/query$")
"""Rutas POST de solo lectura que se permiten en modo «ver como usuario»."""


def _check_view_as_read_only(request: Request) -> None:
    if VIEW_AS_HEADER not in request.headers or request.method in SAFE_METHODS:
        return
    if not (request.method == "POST" and VIEW_AS_POST_ALLOWED.match(request.url.path)):
        raise ForbiddenError(
            "En modo «ver como usuario» solo se puede consultar", code="view_as_read_only"
        )


def get_user_session(request: Request, db: SessionDep, settings: SettingsDep) -> UserSession:
    """Sesión de la cookie; en métodos que modifican exige la cabecera CSRF de la sesión."""
    token = request.cookies.get(SESSION_COOKIE)
    session = resolve_session(db, settings.auth, token) if token else None
    if session is None:
        raise NotAuthenticatedError
    _check_view_as_read_only(request)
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


def check_view_as_target(admin: User, target: User) -> None:
    """Un administrador que no es superusuario no puede ver como un superusuario (vería todo)."""
    if target.is_superuser and not admin.is_superuser:
        raise ForbiddenError("Solo un superusuario puede ver la aplicación como otro superusuario")


def get_principal(request: Request, user: CurrentUser, db: SessionDep) -> Principal:
    """Usuario de la sesión o, con ``X-View-As`` y permiso de gestionar usuarios, el usuario que
    el administrador está viendo (solo lectura: ver ``_check_view_as_read_only``)."""
    header = request.headers.get(VIEW_AS_HEADER)
    if not header:
        return Principal.of(user)
    if not Principal.of(user).has(Permission.USERS_MANAGE):
        raise ForbiddenError("No tienes permiso para ver la aplicación como otro usuario")
    target = db.get(User, int(header)) if header.isdigit() else None
    if target is None or not target.is_active:
        raise NotFoundError("El usuario no existe o está desactivado")
    check_view_as_target(user, target)
    structlog.contextvars.bind_contextvars(view_as=target.username)
    return Principal.of(target, impersonator=user)


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


def require(*permissions: Permission, any_of: bool = False) -> Any:
    """Dependencia que exige permisos globales (todos, o alguno con ``any_of``).

    Uso: ``actor: Annotated[Principal, require(Permission.USERS_MANAGE)]``.
    """

    def check(principal: CurrentPrincipal) -> Principal:
        allowed = principal.has_any(*permissions) if any_of else principal.has(*permissions)
        if not allowed:
            raise ForbiddenError("No tienes permiso para esta operación")
        return principal

    return Depends(check)


def require_object(object_type: ObjectType, wanted: ObjectPermission, param: str) -> Any:
    """Dependencia que exige un permiso sobre el objeto con el id del parámetro de ruta ``param``.

    Sin ningún permiso sobre el objeto responde 404, para no revelar que existe; con alguno pero no
    el pedido, 403. Si el objeto no existe, el endpoint debe responder 404 igualmente.
    """

    def check(request: Request, principal: CurrentPrincipal, db: SessionDep) -> Principal:
        try:
            object_id = int(request.path_params[param])
        except (KeyError, ValueError) as exc:
            raise NotFoundError("El objeto no existe") from exc
        granted = object_permissions(db, principal, object_type, object_id)
        if wanted not in granted:
            if not granted:
                raise NotFoundError("El objeto no existe")
            raise ForbiddenError("No tienes permiso para esta operación")
        return principal

    return Depends(check)


BEARER_PREFIX = "bearer "


def get_api_principal(request: Request, db: SessionDep, settings: SettingsDep) -> Principal:
    """Usuario de un token de API (``Authorization: Bearer cm_…``) o de la sesión web.

    Solo lo usan los endpoints que aceptan tokens, a través de ``require_scope``.
    """
    header = request.headers.get("authorization", "")
    if header.lower().startswith(BEARER_PREFIX):
        token = resolve_token(
            db,
            header[len(BEARER_PREFIX) :].strip(),
            client_ip=request.client.host if request.client else None,
        )
        if token is None:
            raise InvalidTokenError
        structlog.contextvars.bind_contextvars(user=token.user.username, token=token.prefix)
        request.state.api_token = token
        # Para auditar la llamada al terminar (ver ``api.middleware``).
        request.state.api_call = {
            "token_id": token.id,
            "token_name": token.name,
            "token_prefix": token.prefix,
            "user_id": token.user.id,
            "username": token.user.username,
        }
        return Principal.of(token.user, token_scopes=frozenset(token.scopes.split()))
    user = get_user_session(request, db, settings).user
    return get_principal(request, get_current_user(user), db)


ApiPrincipal = Annotated[Principal, Depends(get_api_principal)]


def require_scope(*scopes: TokenScope) -> Any:
    """Dependencia de los endpoints que aceptan tokens de API: exige al token alguno de
    ``scopes``.

    Con sesión web no se exige ámbito (sí los permisos, que se comprueban aparte).
    """

    def check(principal: ApiPrincipal) -> Principal:
        if principal.token_scopes is not None and not principal.token_scopes & set(scopes):
            raise InsufficientScopeError(" o ".join(scopes))
        return principal

    return Depends(check)
