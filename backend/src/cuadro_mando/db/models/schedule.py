"""Planificación de consultas: cuándo se ejecutan y con qué valores de los parámetros."""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin
from cuadro_mando.db.models.query import SavedQuery
from cuadro_mando.db.types import PortableJSON, UTCDateTime


class QuerySchedule(IdMixin, TimestampMixin, Base):
    """Expresión cron (en una zona horaria) y valores con que el planificador lanza la consulta."""

    __tablename__ = "query_schedule"

    query_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("saved_query.id", ondelete="CASCADE"), unique=True
    )
    cron: Mapped[str] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(64))
    param_values: Mapped[dict[str, Any]] = mapped_column(PortableJSON(), default=dict)
    """Valores de los parámetros (``VALUES`` es palabra reservada en Oracle)."""
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    max_retries: Mapped[int] = mapped_column(Integer, default=3)
    last_enqueued_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())

    query: Mapped[SavedQuery] = relationship()
