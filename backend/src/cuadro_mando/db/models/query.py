"""Consultas SQL guardadas: SQL de solo lectura sobre una conexión, con parámetros y columnas."""

from __future__ import annotations

from typing import Any

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, String, Text, false, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin
from cuadro_mando.db.models.connection import DbConnection
from cuadro_mando.db.models.user import User
from cuadro_mando.db.types import PortableJSON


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

    connection: Mapped[DbConnection] = relationship()
    owner: Mapped[User | None] = relationship()
