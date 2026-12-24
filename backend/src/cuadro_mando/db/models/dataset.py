"""Datasets: datos materializados (Parquet) que consumen cuadros de mando, descargas y la API."""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, Integer, String, false, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin
from cuadro_mando.db.models.query import SavedQuery
from cuadro_mando.db.models.table import InternalTable
from cuadro_mando.db.types import PortableJSON, UTCDateTime


class DatasetKind(StrEnum):
    QUERY = "query"
    """Snapshots de una consulta."""
    TABLE = "table"
    """Tabla interna: hereda los permisos de la tabla."""
    UPLOAD = "upload"
    """Tabla cargada por la API (M3)."""
    SYSTEM = "system"
    """Dataset de la propia aplicación (p. ej., la auditoría): lo genera el planificador."""
    COMBINED = "combined"
    """Cruce de otros datasets (``definition``), sin materializar: ver ``datasets.combined``."""


class SnapshotStatus(StrEnum):
    QUEUED = "queued"
    """En cola, esperando a un worker."""
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Dataset(IdMixin, TimestampMixin, Base):
    """Conjunto de datos. Los de tipo ``query`` heredan los permisos de su consulta y los de tipo
    ``table``, los de su tabla interna."""

    __tablename__ = "dataset"

    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200))
    query_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("saved_query.id", ondelete="CASCADE"), unique=True
    )
    table_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("internal_table.id", ondelete="CASCADE"), unique=True
    )
    current_snapshot_id: Mapped[int | None] = mapped_column(BigInteger)
    """Último snapshot correcto: el que se consulta (sin FK para evitar el ciclo)."""
    system_key: Mapped[str | None] = mapped_column(String(32), unique=True)
    """Clave de un objeto del sistema (``audit``): lo ven quienes tienen ``audit.view``."""
    row_security: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    """Si se aplican las reglas de fila (``DatasetRowRule``). Sin regla que aplique: nada."""
    llm_allowed: Mapped[bool | None] = mapped_column(Boolean)
    """Si sus datos (agregados o una muestra acotada) se pueden enviar al LLM para analizarlos.

    ``None``: sin decidir; vale lo que diga la política (``CM_LLM__DATA_POLICY``)."""

    def llm_allowed_with(self, default: bool) -> bool:
        """Permiso efectivo de envío al LLM: el decidido o, si no, ``default``."""
        return default if self.llm_allowed is None else self.llm_allowed

    llm_masked_columns: Mapped[list[str] | None] = mapped_column(PortableJSON())
    """Columnas cuyos valores nunca se envían al LLM."""
    description: Mapped[str | None] = mapped_column(String(1000))
    definition: Mapped[dict[str, Any] | None] = mapped_column(PortableJSON())
    """Definición de un dataset combinado (``CombinedDefinition``)."""
    owner_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="SET NULL"), index=True
    )
    """Propietario (datasets combinados): tiene todos los permisos sobre él."""

    query: Mapped[SavedQuery | None] = relationship()
    table: Mapped[InternalTable | None] = relationship()


class DatasetSnapshot(IdMixin, Base):
    """Una materialización del dataset: un fichero Parquet y sus metadatos."""

    __tablename__ = "dataset_snapshot"
    __table_args__ = (Index(None, "dataset_id", "started_at"),)

    dataset_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("dataset.id", ondelete="CASCADE")
    )
    status: Mapped[str] = mapped_column(String(16))
    path: Mapped[str | None] = mapped_column(String(500))
    """Ruta del Parquet en el almacenamiento (ver ``cuadro_mando.datasets.storage``)."""
    started_at: Mapped[dt.datetime] = mapped_column(UTCDateTime())
    finished_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime())
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    row_count: Mapped[int | None] = mapped_column(BigInteger)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    sql_hash: Mapped[str | None] = mapped_column(String(64))
    """SHA-256 del SQL y los valores de los parámetros con que se obtuvo."""
    parameters: Mapped[dict[str, Any] | None] = mapped_column(PortableJSON())
    query_version: Mapped[int | None] = mapped_column(Integer)
    """Versión de la consulta con que se obtuvo (``SavedQueryVersion.version``)."""
    columns: Mapped[list[dict[str, Any]] | None] = mapped_column(PortableJSON())
    """Columnas del Parquet: nombre, tipo lógico y tipo de origen."""
    trigger_type: Mapped[str] = mapped_column(String(16), default="manual")
    """Qué lo lanzó: ``schedule``, ``manual``, ``api``…"""
    triggered_by: Mapped[str | None] = mapped_column(String(100))
    attempt: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    """Intento (los fallos de la fuente se reintentan con espera creciente)."""
    error: Mapped[str | None] = mapped_column(String(2000))
