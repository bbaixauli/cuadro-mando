"""Registro de auditoría (``audit_event``), de solo inserción."""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import BigInteger, Index, Integer, String, event
from sqlalchemy.orm import Mapped, Mapper, mapped_column

from cuadro_mando.db.base import Base, IdMixin
from cuadro_mando.db.types import PortableJSON, UTCDateTime, utcnow


class AuditEvent(IdMixin, Base):
    """Evento de auditoría.

    Sin claves ajenas: el evento conserva el usuario y el objeto tal como eran aunque luego se
    borren (por eso guarda también el nombre de usuario). No se modifica ni se borra desde la
    aplicación; la purga por antigüedad la hace un proceso aparte con SQL directo.
    """

    __tablename__ = "audit_event"
    __table_args__ = (
        Index(None, "occurred_at"),
        Index(None, "user_id", "occurred_at"),
        Index(None, "action", "occurred_at"),
        Index(None, "object_type", "object_id"),
    )

    occurred_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow)
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    username: Mapped[str | None] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(64))
    """Acción (ver ``cuadro_mando.audit.AuditAction``)."""
    result: Mapped[str] = mapped_column(String(16))
    """``success``, ``failure`` o ``denied``."""
    object_type: Mapped[str | None] = mapped_column(String(32))
    object_id: Mapped[str | None] = mapped_column(String(64))
    object_name: Mapped[str | None] = mapped_column(String(200))
    client_ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(400))
    request_id: Mapped[str | None] = mapped_column(String(128))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[dict[str, Any] | None] = mapped_column(PortableJSON())


class AuditEventImmutableError(RuntimeError):
    """Se ha intentado modificar o borrar un evento de auditoría con el ORM."""


@event.listens_for(AuditEvent, "before_update")
@event.listens_for(AuditEvent, "before_delete")
def _forbid_changes(_mapper: Mapper[AuditEvent], _conn: object, target: AuditEvent) -> None:
    raise AuditEventImmutableError(f"Los eventos de auditoría no se modifican (id={target.id})")
