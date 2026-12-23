"""Exportaciones asíncronas de datasets (las grandes): las prepara un worker y caducan."""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin
from cuadro_mando.db.models.dataset import Dataset
from cuadro_mando.db.types import PortableJSON, UTCDateTime


class DatasetExport(IdMixin, TimestampMixin, Base):
    """Fichero exportado de un dataset para un usuario. ``status``: ``SnapshotStatus``."""

    __tablename__ = "dataset_export"
    __table_args__ = (Index(None, "user_id", "created_at"),)

    dataset_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("dataset.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("app_user.id", ondelete="CASCADE"))
    export_format: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(16))
    spec: Mapped[dict[str, Any]] = mapped_column(PortableJSON())
    """Consulta sobre el dataset (filtros, agrupación, orden) tal como se pidió."""
    policy: Mapped[dict[str, Any] | None] = mapped_column(PortableJSON())
    """Seguridad de datos del usuario al pedirla (se aplica igual al prepararla)."""
    snapshot_id: Mapped[int | None] = mapped_column(BigInteger)
    """Snapshot del que se exportó (sin clave ajena: la retención puede borrarlo)."""
    path: Mapped[str | None] = mapped_column(String(500))
    file_name: Mapped[str] = mapped_column(String(200))
    row_count: Mapped[int | None] = mapped_column(BigInteger)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(String(2000))
    finished_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    expires_at: Mapped[dt.datetime] = mapped_column(UTCDateTime())

    dataset: Mapped[Dataset] = relationship()
