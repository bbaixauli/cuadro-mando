"""Clase base declarativa y mixins comunes de los modelos."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import BigInteger, Identity, MetaData
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from cuadro_mando.db.naming import NAMING_CONVENTION
from cuadro_mando.db.types import UTCDateTime, utcnow


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class IdMixin:
    """Clave primaria ``BIGINT`` autogenerada (columna identidad en ambos motores)."""

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)


class TimestampMixin:
    """Fechas de creación y modificación en UTC, calculadas en Python (sin funciones de BBDD)."""

    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(
        UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False
    )
