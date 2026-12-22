"""Factories de datos de prueba (factory_boy) para los modelos de la BBDD interna.

Usa las funciones tipadas (``crear_*``) en las pruebas; la sesión la asigna el fixture ``factories``
(ver ``tests/integration/db/conftest.py``) mediante :func:`usar_sesion`.
"""

from __future__ import annotations

from typing import Any, cast

from factory.alchemy import SQLAlchemyModelFactory
from factory.declarations import LazyFunction, Sequence
from factory.faker import Faker
from sqlalchemy.orm import Session

from cuadro_mando.db.models import AppConfig

_sesion: Session | None = None


def usar_sesion(sesion: Session | None) -> None:
    global _sesion  # noqa: PLW0603
    _sesion = sesion


def _sesion_actual() -> Session:
    if _sesion is None:
        raise RuntimeError("Las factories necesitan el fixture 'factories'")
    return _sesion


class BaseFactory(SQLAlchemyModelFactory):
    class Meta:
        abstract = True
        sqlalchemy_session_factory = _sesion_actual
        sqlalchemy_session_persistence = "flush"


class AppConfigFactory(BaseFactory):
    class Meta:
        model = AppConfig

    # factory_boy no tipa sus declaraciones
    name = Sequence(lambda n: f"parametro.{n}")  # type: ignore[no-untyped-call]
    value = LazyFunction(lambda: {"activo": True, "limite": 100})  # type: ignore[no-untyped-call]
    description = Faker("sentence", locale="es_ES")  # type: ignore[no-untyped-call]


def crear_app_config(**kwargs: Any) -> AppConfig:
    return cast(AppConfig, AppConfigFactory.create(**kwargs))
