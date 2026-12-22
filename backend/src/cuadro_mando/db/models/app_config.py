"""Parámetros de configuración de la aplicación modificables en tiempo de ejecución."""

from __future__ import annotations

from typing import Any

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from cuadro_mando.db.base import Base, TimestampMixin
from cuadro_mando.db.types import PortableJSON


class AppConfig(TimestampMixin, Base):
    __tablename__ = "app_config"

    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(PortableJSON(), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
