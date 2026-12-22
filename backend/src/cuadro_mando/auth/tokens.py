"""Tokens de API: generación, validación y revocación.

Formato: ``cm_<prefijo>_<secreto>``. Solo se guarda el hash SHA-256 del token completo; el prefijo
se guarda aparte para reconocerlo en las listas. Un token actúa con los permisos de su usuario,
limitados por sus ámbitos, y solo en los endpoints que aceptan tokens (``require_scope``).
"""

from __future__ import annotations

import datetime as dt
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.auth.service import hash_token
from cuadro_mando.config import AuthSettings
from cuadro_mando.db.models import ApiToken, User
from cuadro_mando.db.types import utcnow

log = structlog.get_logger(__name__)

TOKEN_PREFIX = "cm_"  # noqa: S105 (prefijo público, no es un secreto)
TOUCH_INTERVAL = dt.timedelta(seconds=60)


class TokenScope(StrEnum):
    READ = "read"
    """Lectura y descarga de datos."""
    UPLOAD = "upload"
    """Carga de datos en tablas."""


class TokenStatus(StrEnum):
    ACTIVE = "active"
    EXPIRED = "expired"
    REVOKED = "revoked"


def parse_scopes(value: str) -> frozenset[TokenScope]:
    known = {s.value for s in TokenScope}
    return frozenset(TokenScope(s) for s in value.split() if s in known)


def token_status(token: ApiToken, now: dt.datetime | None = None) -> TokenStatus:
    now = now or utcnow()
    if token.revoked_at is not None:
        return TokenStatus.REVOKED
    if token.expires_at <= now:
        return TokenStatus.EXPIRED
    return TokenStatus.ACTIVE


@dataclass(frozen=True)
class NewToken:
    value: str
    """Token completo: solo está disponible al crearlo."""
    token: ApiToken


def create_token(
    db: Session,
    settings: AuthSettings,
    user: User,
    *,
    name: str,
    scopes: Iterable[TokenScope],
    expires_in_days: int,
    created_by: User | None = None,
    now: dt.datetime | None = None,
) -> NewToken:
    now = now or utcnow()
    days = min(expires_in_days, settings.api_token_max_days)
    prefix = TOKEN_PREFIX + secrets.token_hex(4)
    value = f"{prefix}_{secrets.token_urlsafe(32)}"
    token = ApiToken(
        user_id=user.id,
        name=name.strip(),
        token_hash=hash_token(value),
        prefix=prefix,
        scopes=" ".join(sorted(set(scopes))),
        created_at=now,
        created_by_id=created_by.id if created_by else None,
        expires_at=now + dt.timedelta(days=days),
    )
    db.add(token)
    db.flush()
    return NewToken(value, token)


def resolve_token(
    db: Session, value: str, *, client_ip: str | None = None, now: dt.datetime | None = None
) -> ApiToken | None:
    """Token válido (no revocado ni caducado, de un usuario activo) o ``None``.

    Registra el último uso como mucho una vez por minuto.
    """
    if not value.startswith(TOKEN_PREFIX):
        return None
    now = now or utcnow()
    token = db.scalars(select(ApiToken).where(ApiToken.token_hash == hash_token(value))).first()
    if token is None or token_status(token, now) != TokenStatus.ACTIVE or not token.user.is_active:
        return None
    if token.last_used_at is None or now - token.last_used_at >= TOUCH_INTERVAL:
        token.last_used_at = now
        token.last_used_ip = client_ip
    return token


def revoke_token(token: ApiToken, now: dt.datetime | None = None) -> None:
    if token.revoked_at is None:
        token.revoked_at = now or utcnow()
