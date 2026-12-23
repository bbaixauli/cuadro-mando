"""Servicio de conexiones: parámetros de conexión a partir de la configuración y secretos."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.config import ConnectionsSettings
from cuadro_mando.connectors import ConnectionParams
from cuadro_mando.connectors.pool import ConnectionPool, PoolRegistry
from cuadro_mando.connectors.query import QueryLimits
from cuadro_mando.crypto import SecretBox
from cuadro_mando.db.models import DbConnection, DbCredential, DbServer, ServerEngine, TlsMode

PASSWORD_PURPOSE = "db_credential.password"  # noqa: S105 (propósito, no contraseña)


def encrypt_password(box: SecretBox, password: str) -> str:
    return box.encrypt(password, PASSWORD_PURPOSE)


def params_for(
    box: SecretBox,
    server: DbServer,
    credential: DbCredential,
    *,
    schema: str | None,
    timeout_seconds: int,
    query_timeout_seconds: int = 300,
) -> ConnectionParams:
    return ConnectionParams(
        engine=ServerEngine(server.engine),
        host=server.host,
        port=server.port,
        database=server.database,
        username=credential.username,
        password=box.decrypt(credential.password_encrypted, PASSWORD_PURPOSE),
        tls_mode=TlsMode(server.tls_mode),
        ca_cert=server.ca_cert,
        schema=schema,
        timeout_seconds=timeout_seconds,
        query_timeout_seconds=query_timeout_seconds,
        use_sid=server.use_sid and server.engine == ServerEngine.ORACLE,
    )


def connection_params(
    box: SecretBox, connection: DbConnection, settings: ConnectionsSettings
) -> ConnectionParams:
    return params_for(
        box,
        connection.server,
        connection.credential,
        schema=connection.default_schema,
        timeout_seconds=settings.connect_timeout_seconds,
        query_timeout_seconds=connection.query_timeout_seconds or settings.query_timeout_seconds,
    )


def query_limits(connection: DbConnection, settings: ConnectionsSettings) -> QueryLimits:
    """Límites por defecto de una consulta contra ``connection``."""
    return QueryLimits(
        max_rows=connection.max_rows or settings.max_rows,
        batch_size=settings.fetch_batch_size,
    )


def pool_for(
    registry: PoolRegistry,
    box: SecretBox,
    connection: DbConnection,
    settings: ConnectionsSettings,
) -> ConnectionPool:
    """Pool de ``connection`` (se sustituye si han cambiado sus parámetros)."""
    return registry.pool(
        connection.id,
        connection_params(box, connection, settings),
        connection.max_concurrency or settings.pool_max_size,
    )


def rotate_secrets(db: Session, box: SecretBox) -> int:
    """Vuelve a cifrar con la clave actual los secretos cifrados con otra. Devuelve cuántos."""
    rotated = 0
    for credential in db.scalars(select(DbCredential).order_by(DbCredential.id)):
        if box.needs_rotation(credential.password_encrypted):
            plain = box.decrypt(credential.password_encrypted, PASSWORD_PURPOSE)
            credential.password_encrypted = encrypt_password(box, plain)
            rotated += 1
    return rotated
