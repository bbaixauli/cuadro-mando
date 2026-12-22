"""Creación del engine y de las sesiones de la BBDD interna."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from cuadro_mando.config import DatabaseSettings
from cuadro_mando.db.naming import MAX_IDENTIFIER_LENGTH


def create_engine(
    url: str | URL, settings: DatabaseSettings | None = None, **kwargs: Any
) -> Engine:
    """Crea un engine para la BBDD interna aplicando las reglas de portabilidad.

    En Oracle, el dialecto se comporta como la versión ``oracle_compat_version`` (19c por defecto)
    aunque el servidor sea más moderno: así Oracle 23ai (usado en CI) genera el mismo DDL que 19c
    (sin ``BOOLEAN`` ni ``JSON`` nativos).
    """
    settings = settings or DatabaseSettings()
    url = make_url(url)
    options: dict[str, Any] = {
        "pool_pre_ping": True,
        "pool_recycle": settings.pool_recycle_seconds,
        "echo": settings.echo,
    }
    if url.get_backend_name() != "sqlite":
        options |= {"pool_size": settings.pool_size, "max_overflow": settings.max_overflow}
    if url.get_backend_name() == "oracle":
        options["max_identifier_length"] = MAX_IDENTIFIER_LENGTH
    options |= kwargs

    engine = sa.create_engine(url, **options)
    if engine.dialect.name == "oracle":
        _limit_oracle_version(engine, settings.oracle_compat_version)
    return engine


def _limit_oracle_version(engine: Engine, compat: tuple[int, ...]) -> None:
    dialect: Any = engine.dialect
    original = dialect._get_server_version_info

    def server_version_info(connection: Any) -> tuple[int, ...]:
        real: tuple[int, ...] = original(connection)
        dialect.real_server_version_info = real
        return min(real, compat)

    dialect._get_server_version_info = server_version_info


def engine_from_settings(settings: DatabaseSettings) -> Engine:
    return create_engine(settings.url.get_secret_value(), settings)


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def transaction(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Sesión con commit al salir sin errores y rollback en caso contrario."""
    with factory() as session, session.begin():
        yield session
