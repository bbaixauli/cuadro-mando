"""Tablas internas: datos mantenidos desde la aplicación (catálogos, mapeos, festivos…).

Las filas se guardan en la BBDD interna (``InternalTableRow``) y cada cambio publica un snapshot
Parquet de su dataset, así que se consultan, descargan y protegen como cualquier otro dataset.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import BigInteger, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin
from cuadro_mando.db.models.user import User
from cuadro_mando.db.types import PortableJSON


class InternalTable(IdMixin, TimestampMixin, Base):
    """Definición de una tabla interna. Sus permisos son los de ``ObjectType.TABLE``.

    ``columns`` guarda la definición validada por ``cuadro_mando.tables.schema`` (nombre, tipo,
    etiqueta y si es obligatoria) y ``key_columns``, las columnas que identifican cada fila.
    """

    __tablename__ = "internal_table"

    name: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str | None] = mapped_column(String(1000))
    columns: Mapped[list[dict[str, Any]]] = mapped_column(PortableJSON())
    key_columns: Mapped[list[str]] = mapped_column(PortableJSON())
    owner_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="SET NULL"), index=True
    )
    """Propietario: tiene todos los permisos sobre la tabla."""

    owner: Mapped[User | None] = relationship()


class InternalTableRow(IdMixin, TimestampMixin, Base):
    """Una fila: valores JSON por nombre de columna y su clave canónica (única en la tabla)."""

    __tablename__ = "internal_table_row"
    __table_args__ = (UniqueConstraint("table_id", "row_key"),)

    table_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("internal_table.id", ondelete="CASCADE"), index=True
    )
    row_key: Mapped[str] = mapped_column(String(1000))
    """Valores de las columnas clave en JSON canónico."""
    data: Mapped[dict[str, Any]] = mapped_column(PortableJSON())
