"""Entorno de Alembic.

La URL se toma, por este orden, de ``config.attributes["connection"]`` (conexión ya abierta),
de la opción ``sqlalchemy.url`` o de la configuración de la aplicación (``CM_DATABASE__URL``).
"""

from __future__ import annotations

from alembic import context
from sqlalchemy.engine import Connection

from cuadro_mando.config import get_settings
from cuadro_mando.db.engine import create_engine
from cuadro_mando.db.models import Base

config = context.config
target_metadata = Base.metadata


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url")
        or get_settings().database.url.get_secret_value(),
        target_metadata=target_metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection: Connection | None = config.attributes.get("connection")
    if connection is not None:
        _run(connection)
        return
    settings = get_settings().database
    url = config.get_main_option("sqlalchemy.url") or settings.url.get_secret_value()
    engine = create_engine(url, settings)
    try:
        with engine.connect() as conn:
            _run(conn)
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
