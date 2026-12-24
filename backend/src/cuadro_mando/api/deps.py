"""Dependencias comunes de FastAPI."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker
from starlette.datastructures import State

from cuadro_mando.config import Settings
from cuadro_mando.runtime_settings import SettingsProvider


def current_settings(state: State) -> Settings:
    """Configuración efectiva: la del entorno con la de la administración (#98)."""
    provider: SettingsProvider | None = getattr(state, "settings_provider", None)
    if provider is not None:
        return provider.current()
    settings: Settings = state.settings
    return settings


def get_settings(request: Request) -> Settings:
    return current_settings(request.app.state)


def get_session(request: Request) -> Iterator[Session]:
    """Sesión de la BBDD interna por petición: commit si termina sin error, rollback si no.

    Se declara con ``scope="function"`` para que el commit se haga antes de enviar la respuesta:
    con el ámbito por defecto se haría después, y el cliente podría leer datos antiguos en la
    petición siguiente (o recibir un 2xx de un commit que luego falla).
    """
    factory: sessionmaker[Session] = request.app.state.session_factory
    with factory() as session, session.begin():
        yield session


SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
