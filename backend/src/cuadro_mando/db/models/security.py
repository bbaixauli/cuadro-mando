"""Seguridad de datos por dataset: reglas de fila y roles exentos."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, Column, ForeignKey, Index, Integer, String, Table
from sqlalchemy.orm import Mapped, mapped_column

from cuadro_mando.db.base import Base, IdMixin
from cuadro_mando.db.types import PortableJSON


class RowRuleSource(StrEnum):
    ATTRIBUTE = "attribute"
    """Valores de un atributo del usuario (``username``, ``email``, atributos LDAP o locales)."""
    FIXED = "fixed"
    """Lista fija de valores."""
    TABLE = "table"
    """Valores de una tabla interna de mapeo: los de ``table_value_column`` en las filas cuya
    ``table_match_column`` es el atributo ``attribute`` del usuario (``username`` por defecto)."""


class DatasetRowRule(IdMixin, Base):
    """``columna IN (valores)`` obligatorio para los usuarios de un rol (o de todos).

    Con la seguridad de fila activa en el dataset, un usuario ve las filas que cumplen **todas**
    las reglas de alguno de sus grupos (cada rol, más el grupo «todos»). Sin ninguna regla que le
    aplique, no ve nada.
    """

    __tablename__ = "dataset_row_rule"

    dataset_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("dataset.id", ondelete="CASCADE"), index=True
    )
    role_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app_role.id", ondelete="CASCADE"), index=True
    )
    """Rol al que se aplica; ``None``: a todos los usuarios."""
    column_name: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(20))
    attribute: Mapped[str | None] = mapped_column(String(100))
    fixed_values: Mapped[list[Any] | None] = mapped_column(PortableJSON())
    table_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("internal_table.id"), index=True
    )
    """Tabla de mapeo (no se puede borrar mientras la use una regla: quitar la regla abriría
    el acceso)."""
    table_match_column: Mapped[str | None] = mapped_column(String(200))
    table_value_column: Mapped[str | None] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer, default=0)


class DatasetAggRule(IdMixin, Base):
    """Agregación obligatoria para los usuarios de un rol (o de todos) en un dataset.

    Quien está sujeto a alguna solo puede consultar datos agregados, agrupando y filtrando por las
    columnas permitidas (la unión de las de sus reglas) y, si se indica, sin grupos de menos de
    ``min_group_size`` filas (el menor de sus reglas).
    """

    __tablename__ = "dataset_agg_rule"

    dataset_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("dataset.id", ondelete="CASCADE"), index=True
    )
    role_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app_role.id", ondelete="CASCADE"), index=True
    )
    group_by: Mapped[list[str]] = mapped_column(PortableJSON())
    """Columnas por las que se permite agrupar (y filtrar)."""
    min_group_size: Mapped[int | None] = mapped_column(Integer)


dataset_row_exempt = Table(
    "dataset_row_exempt",
    Base.metadata,
    Column(
        "dataset_id", BigInteger, ForeignKey("dataset.id", ondelete="CASCADE"), primary_key=True
    ),
    Column("role_id", BigInteger, ForeignKey("app_role.id", ondelete="CASCADE"), primary_key=True),
    Index(None, "role_id"),
)
"""Roles exentos de la seguridad de datos de un dataset (filas y agregación)."""
