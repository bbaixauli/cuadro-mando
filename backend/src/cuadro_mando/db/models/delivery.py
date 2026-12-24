"""Envío de los resultados de las consultas planificadas a otros sistemas (#100).

- ``DeliveryTarget``: un sitio al que se entrega (carpeta de red, FTP, SFTP, REST), definido por
  la administración con su credencial. El correo no tiene destino: usa el servidor de la
  configuración (``CM_MAIL__*``).
- ``QueryDelivery``: un envío de una consulta (a qué destino, en qué formato y con qué nombre).
- ``DeliveryRun``: cada entrega de un envío, con su resultado.
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin
from cuadro_mando.db.models.connection import DbCredential
from cuadro_mando.db.models.query import SavedQuery
from cuadro_mando.db.types import PortableJSON, UTCDateTime


class DeliveryKind(StrEnum):
    EMAIL = "email"
    SMB = "smb"
    """Carpeta de red (SMB 2/3)."""
    FTP = "ftp"
    """FTP o FTPS (FTP con TLS explícito)."""
    SFTP = "sftp"
    REST = "rest"


class DeliveryStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    """No se ha entregado a propósito (p. ej. resultado sin filas con «omitir si no hay filas»)."""


class DeliveryTarget(IdMixin, TimestampMixin, Base):
    """Destino de los envíos: tipo, dirección, credencial y opciones (CA, proxy, huella SSH…)."""

    __tablename__ = "delivery_target"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(16))
    address: Mapped[str] = mapped_column(String(2000))
    """``\\\\servidor\\recurso``, ``ftp://host:21/ruta``, ``sftp://host:22/ruta`` o una URL."""
    credential_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("db_credential.id"), index=True
    )
    options: Mapped[dict[str, Any]] = mapped_column(PortableJSON(), default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    credential: Mapped[DbCredential | None] = relationship()


class QueryDelivery(IdMixin, TimestampMixin, Base):
    """Envío del resultado de una consulta planificada."""

    __tablename__ = "query_delivery"

    query_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("saved_query.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(16))
    target_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("delivery_target.id"), index=True
    )
    """Vacío en el correo."""
    export_format: Mapped[str] = mapped_column(String(8))
    file_name: Mapped[str | None] = mapped_column(String(300))
    """Plantilla del nombre del fichero (sin extensión); vacía, la de las descargas."""
    options: Mapped[dict[str, Any]] = mapped_column(PortableJSON(), default=dict)
    """Según el tipo: direcciones, asunto y texto; ruta; separador CSV, ZIP, avisos de fallo…"""
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    skip_empty: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str | None] = mapped_column(String(100))

    query: Mapped[SavedQuery] = relationship()
    target: Mapped[DeliveryTarget | None] = relationship()


class DeliveryRun(IdMixin, Base):
    """Una entrega: qué snapshot, a dónde, con qué resultado y, si hay, su enlace público."""

    __tablename__ = "delivery_run"
    __table_args__ = (Index(None, "delivery_id", "created_at"),)

    delivery_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("query_delivery.id", ondelete="CASCADE")
    )
    snapshot_id: Mapped[int] = mapped_column(BigInteger)
    """Sin clave ajena: la retención puede borrar el snapshot."""
    status: Mapped[str] = mapped_column(String(16))
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime())
    started_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    file_name: Mapped[str | None] = mapped_column(String(300))
    row_count: Mapped[int | None] = mapped_column(BigInteger)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(String(2000))
    detail: Mapped[dict[str, Any] | None] = mapped_column(PortableJSON())
    """A dónde se ha entregado (ruta, direcciones…) y cómo (adjunto o enlace)."""
    triggered_by: Mapped[str | None] = mapped_column(String(100))
    """Quien pidió reenviarla; vacío en las entregas tras una ejecución planificada."""
    link_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    """SHA-256 del token del enlace público (el token solo va en el correo)."""
    link_path: Mapped[str | None] = mapped_column(String(500))
    """Fichero del enlace en el almacenamiento; vacío al caducar o revocarlo."""
    link_expires_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    link_downloads: Mapped[int] = mapped_column(Integer, default=0)

    delivery: Mapped[QueryDelivery] = relationship()
