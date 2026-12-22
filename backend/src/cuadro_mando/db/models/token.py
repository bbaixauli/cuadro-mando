"""Tokens de API (personales y de cuentas de servicio)."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin
from cuadro_mando.db.models import user as _user  # noqa: F401  (app_user antes de la FK)
from cuadro_mando.db.types import UTCDateTime

if TYPE_CHECKING:
    from cuadro_mando.db.models.user import User


class ApiToken(IdMixin, Base):
    """Token de API. Solo se guarda el hash SHA-256; el valor se muestra una vez al crearlo."""

    __tablename__ = "api_token"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefix: Mapped[str] = mapped_column(String(20))
    """Parte visible del token (``cm_xxxxxxxx``) para reconocerlo en las listas."""
    scopes: Mapped[str] = mapped_column(String(200))
    """Ámbitos separados por espacios (ver ``cuadro_mando.auth.tokens.TokenScope``)."""
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime())
    created_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="SET NULL")
    )
    expires_at: Mapped[dt.datetime] = mapped_column(UTCDateTime())
    revoked_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    last_used_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    last_used_ip: Mapped[str | None] = mapped_column(String(64))

    user: Mapped[User] = relationship(foreign_keys=[user_id])
