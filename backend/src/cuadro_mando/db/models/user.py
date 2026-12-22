"""Usuarios (locales y, en el futuro, LDAP) y sesiones web."""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin
from cuadro_mando.db.types import PortableJSON, UTCDateTime

if TYPE_CHECKING:
    from cuadro_mando.db.models.role import Role


class AuthSource(StrEnum):
    LOCAL = "local"
    LDAP = "ldap"
    SERVICE = "service"
    """Cuenta de servicio: sin contraseña ni sesiones, solo tokens de API."""


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "app_user"

    username: Mapped[str] = mapped_column(String(100), unique=True)
    """Siempre en minúsculas (ver ``normalize_username``)."""
    display_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(254))
    auth_source: Mapped[str] = mapped_column(String(20), default=AuthSource.LOCAL)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    last_login_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    password_changed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    external_dn: Mapped[str | None] = mapped_column(String(1000))
    """DN en el directorio (usuarios LDAP)."""
    attributes: Mapped[dict[str, list[str]] | None] = mapped_column(PortableJSON())
    """Atributos sincronizados del directorio (``CM_LDAP__EXTRA_ATTRIBUTES``), p. ej. para reglas
    de fila."""
    synced_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())

    sessions: Mapped[list[UserSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    roles: Mapped[list[Role]] = relationship(
        secondary="user_role", back_populates="users", lazy="selectin", order_by="Role.name"
    )


class UserSession(Base):
    """Sesión web. Solo se guarda el hash SHA-256 del token de la cookie."""

    __tablename__ = "user_session"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="CASCADE"), index=True
    )
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime())
    last_seen_at: Mapped[dt.datetime] = mapped_column(UTCDateTime())
    expires_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), index=True)
    client_ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(500))

    user: Mapped[User] = relationship(back_populates="sessions")
