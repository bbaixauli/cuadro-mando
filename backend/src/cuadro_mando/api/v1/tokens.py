"""Tokens de API personales y comprobación de un token (``/auth/whoami``)."""

from __future__ import annotations

import datetime as dt
from http import HTTPStatus
from typing import Annotated

import structlog
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import ConflictError, ErrorResponse, NotFoundError
from cuadro_mando.api.v1.schemas import UserOut
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.deps import ApiPrincipal, CurrentUser
from cuadro_mando.auth.permissions import Permission
from cuadro_mando.auth.tokens import (
    TokenScope,
    TokenStatus,
    create_token,
    parse_scopes,
    revoke_token,
    token_status,
)
from cuadro_mando.db.models import ApiToken, AuthSource, User

log = structlog.get_logger(__name__)
router = APIRouter(tags=["tokens de API"], responses={401: {"model": ErrorResponse}})


class TokenCreate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    scopes: Annotated[list[TokenScope], Field(min_length=1)]
    expires_in_days: Annotated[
        int, Field(ge=1, description="Se limita a CM_AUTH__API_TOKEN_MAX_DAYS.")
    ] = 90

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("El nombre no puede estar vacío")
        return value.strip()


class TokenOut(BaseModel):
    id: int
    name: str
    prefix: str
    scopes: list[TokenScope]
    status: TokenStatus
    created_at: dt.datetime
    expires_at: dt.datetime
    revoked_at: dt.datetime | None
    last_used_at: dt.datetime | None
    last_used_ip: str | None

    @classmethod
    def of(cls, token: ApiToken) -> TokenOut:
        return cls(
            id=token.id,
            name=token.name,
            prefix=token.prefix,
            scopes=sorted(parse_scopes(token.scopes)),
            status=token_status(token),
            created_at=token.created_at,
            expires_at=token.expires_at,
            revoked_at=token.revoked_at,
            last_used_at=token.last_used_at,
            last_used_ip=token.last_used_ip,
        )


class TokenCreated(TokenOut):
    token: str = Field(description="Valor del token: solo se muestra ahora.")


class WhoAmI(BaseModel):
    user: UserOut
    permissions: list[Permission]
    scopes: list[TokenScope] | None = Field(description="Ámbitos del token; null con sesión web.")
    token: TokenOut | None


def list_tokens_of(db: SessionDep, user: User) -> list[TokenOut]:
    tokens = db.scalars(
        select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.created_at.desc())
    )
    return [TokenOut.of(t) for t in tokens]


def get_token_of(db: SessionDep, user: User, token_id: int) -> ApiToken:
    token = db.get(ApiToken, token_id)
    if token is None or token.user_id != user.id:
        raise NotFoundError("El token no existe")
    return token


def audit_token(audit: AuditDep, action: AuditAction, actor: User, token: ApiToken) -> None:
    audit(
        action,
        actor,
        object_type=AuditObjectType.TOKEN,
        object_id=token.id,
        object_name=token.name,
        detail={
            "prefix": token.prefix,
            "owner": token.user.username,
            "scopes": token.scopes.split(),
            "expires_at": token.expires_at.isoformat(),
        },
    )


def new_token_for(  # noqa: PLR0917 (datos del token y dependencias)
    db: SessionDep,
    settings: SettingsDep,
    user: User,
    body: TokenCreate,
    created_by: User,
    audit: AuditDep,
) -> TokenCreated:
    new = create_token(
        db,
        settings.auth,
        user,
        name=body.name,
        scopes=body.scopes,
        expires_in_days=body.expires_in_days,
        created_by=created_by,
    )
    audit_token(audit, AuditAction.TOKEN_CREATE, created_by, new.token)
    log.info(
        "token_creado",
        username=user.username,
        token=new.token.prefix,
        ambitos=new.token.scopes,
        por=created_by.username,
    )
    return TokenCreated(**TokenOut.of(new.token).model_dump(), token=new.value)


@router.get(
    "/auth/whoami",
    response_model=WhoAmI,
    summary="Usuario y ámbitos de la credencial",
    description="Acepta token de API (`Authorization: Bearer cm_…`) o sesión web. Sirve para "
    "comprobar un token.",
)
def whoami(request: Request, principal: ApiPrincipal) -> WhoAmI:
    token: ApiToken | None = getattr(request.state, "api_token", None)
    return WhoAmI(
        user=UserOut.of(principal.user),
        permissions=sorted(principal.permissions),
        scopes=sorted(parse_scopes(token.scopes)) if token else None,
        token=TokenOut.of(token) if token else None,
    )


@router.get("/tokens", response_model=list[TokenOut], summary="Mis tokens de API")
def list_my_tokens(db: SessionDep, user: CurrentUser) -> list[TokenOut]:
    return list_tokens_of(db, user)


@router.post(
    "/tokens",
    response_model=TokenCreated,
    status_code=HTTPStatus.CREATED,
    summary="Crear un token de API personal",
    description="El valor del token solo se devuelve en esta respuesta.",
)
def create_my_token(
    body: TokenCreate, db: SessionDep, settings: SettingsDep, user: CurrentUser, audit: AuditDep
) -> TokenCreated:
    if user.auth_source == AuthSource.SERVICE:  # no tienen sesión; por si acaso
        raise ConflictError("Las cuentas de servicio reciben los tokens de un administrador")
    return new_token_for(db, settings, user, body, user, audit)


@router.delete(
    "/tokens/{token_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Revocar uno de mis tokens",
    responses={404: {"model": ErrorResponse}},
)
def revoke_my_token(token_id: int, db: SessionDep, user: CurrentUser, audit: AuditDep) -> None:
    token = get_token_of(db, user, token_id)
    revoke_token(token)
    audit_token(audit, AuditAction.TOKEN_REVOKE, user, token)
    log.info("token_revocado", username=user.username, token=token.prefix, por=user.username)
