"""Consultas SQL guardadas: SQL de solo lectura sobre una conexión, con parámetros y columnas."""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin
from cuadro_mando.db.models.connection import DbConnection
from cuadro_mando.db.models.user import User
from cuadro_mando.db.types import PortableJSON, UTCDateTime, utcnow


class SavedQuery(IdMixin, TimestampMixin, Base):
    """Consulta SQL. Sus permisos por objeto son los de ``ObjectType.QUERY``.

    ``parameters`` y ``columns`` guardan las definiciones validadas por la API (ver
    ``cuadro_mando.queries``): parámetros enlazados (``:nombre``) y metadatos de las columnas del
    resultado (etiqueta y formato).
    """

    __tablename__ = "saved_query"

    name: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str | None] = mapped_column(String(1000))
    connection_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("db_connection.id"), index=True
    )
    sql_text: Mapped[str] = mapped_column(Text)
    parameters: Mapped[list[dict[str, Any]]] = mapped_column(PortableJSON(), default=list)
    columns: Mapped[list[dict[str, Any]]] = mapped_column(PortableJSON(), default=list)
    owner_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="SET NULL"), index=True
    )
    """Propietario: tiene todos los permisos sobre la consulta."""
    on_demand: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    """Quien tiene permiso ``execute`` puede lanzarla contra la fuente (desactivado por defecto)."""
    on_demand_interval: Mapped[int] = mapped_column(
        Integer, default=300, server_default=text("300")
    )
    """Segundos mínimos entre ejecuciones bajo demanda (*rate limit* por consulta)."""
    version: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    """Número de la versión actual de la definición (ver ``SavedQueryVersion``)."""
    retention: Mapped[dict[str, int] | None] = mapped_column(PortableJSON())
    """Retención propia de sus snapshots (``RetentionPolicy.to_json``); ``None``: la general."""

    connection: Mapped[DbConnection] = relationship()
    owner: Mapped[User | None] = relationship()


class SavedQueryVersion(IdMixin, Base):
    """Versión de la definición de una consulta: copia de nombre, descripción, conexión, SQL,
    parámetros y columnas tal como quedaron al guardarla.

    La conexión se guarda por id y nombre, sin clave ajena: una versión antigua no impide borrar
    la conexión que usaba.
    """

    __tablename__ = "saved_query_version"
    __table_args__ = (UniqueConstraint("query_id", "version"),)

    query_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("saved_query.id", ondelete="CASCADE")
    )
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(1000))
    connection_id: Mapped[int] = mapped_column(BigInteger)
    connection_name: Mapped[str] = mapped_column(String(200))
    sql_text: Mapped[str] = mapped_column(Text)
    parameters: Mapped[list[dict[str, Any]]] = mapped_column(PortableJSON(), default=list)
    columns: Mapped[list[dict[str, Any]]] = mapped_column(PortableJSON(), default=list)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow)
    created_by: Mapped[str | None] = mapped_column(String(100))
    """Usuario que la guardó (texto: se conserva aunque el usuario se borre)."""
    restored_from: Mapped[int | None] = mapped_column(Integer)
    """Si se creó restaurando otra versión, el número de esa versión."""
