"""Cuadros de mando: especificación JSON (borrador y versión publicada)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin
from cuadro_mando.db.models.user import User
from cuadro_mando.db.types import PortableJSON, UTCDateTime


class Dashboard(IdMixin, TimestampMixin, Base):
    """Cuadro de mando. Sus permisos por objeto son los de ``ObjectType.DASHBOARD``.

    ``spec`` es el borrador que edita quien tiene ``edit``; ``published_spec``, la versión que
    ven los demás (``None``: sin publicar). ``revision`` aumenta con cada guardado y sirve para
    detectar cambios concurrentes.
    """

    __tablename__ = "dashboard"

    name: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str | None] = mapped_column(String(1000))
    spec: Mapped[dict[str, Any]] = mapped_column(PortableJSON())
    published_spec: Mapped[dict[str, Any] | None] = mapped_column(PortableJSON())
    published_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    system_key: Mapped[str | None] = mapped_column(String(32), unique=True)
    """Cuadro del sistema (``usage``), instalado por migración: no se borra."""
    owner_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="SET NULL"), index=True
    )

    owner: Mapped[User | None] = relationship()
