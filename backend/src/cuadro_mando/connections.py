"""Servicio de conexiones: parámetros de conexión a partir de la configuración y secretos."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.config import ConnectionsSettings
from cuadro_mando.connectors import ConnectionParams
from cuadro_mando.connectors.pool import ConnectionPool, PoolRegistry
from cuadro_mando.connectors.query import QueryLimits
from cuadro_mando.connectors.rest import RestAuth, RestSource
from cuadro_mando.crypto import SecretBox
from cuadro_mando.db.models import DbConnection, DbCredential, DbServer, ServerEngine, TlsMode

PASSWORD_PURPOSE = "db_credential.password"  # noqa: S105 (propósito, no contraseña)
PRIVATE_KEY_PURPOSE = "db_credential.private_key"


def encrypt_password(box: SecretBox, password: str) -> str:
    return box.encrypt(password, PASSWORD_PURPOSE)


def encrypt_private_key(box: SecretBox, key: str) -> str:
    return box.encrypt(key, PRIVATE_KEY_PURPOSE)


def private_key_of(box: SecretBox, credential: DbCredential) -> str | None:
    """Clave privada SSH descifrada, o ``None`` si la credencial no la tiene."""
    if credential.private_key_encrypted is None:
        return None
    return box.decrypt(credential.private_key_encrypted, PRIVATE_KEY_PURPOSE)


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


class MissingCredentialError(ValueError):
    def __init__(self) -> None:
        super().__init__("La conexión no tiene credencial")


def rest_source_for(
    box: SecretBox,
    server: DbServer,
    credential: DbCredential | None,
    *,
    timeout_seconds: int,
) -> RestSource:
    """Fuente REST de un servidor ``rest`` con su credencial (usuario o client_id y secreto)."""
    options = server.rest_options or {}
    auth = RestAuth(options.get("auth", RestAuth.NONE))
    if auth != RestAuth.NONE and credential is None:
        raise MissingCredentialError
    return RestSource(
        base_url=server.base_url or "",
        auth=auth,
        username=credential.username if credential else None,
        secret=box.decrypt(credential.password_encrypted, PASSWORD_PURPOSE) if credential else None,
        api_key_name=options.get("api_key_name") or "X-API-Key",
        api_key_in=options.get("api_key_in") or "header",
        token_url=options.get("token_url"),
        scope=options.get("scope"),
        headers=options.get("headers") or {},
        proxy=options.get("proxy"),
        tls_verify=server.tls_mode != TlsMode.REQUIRE,
        ca_cert=server.ca_cert,
        timeout_seconds=timeout_seconds,
    )


@dataclass(frozen=True)
class RestParams:
    engine: ServerEngine
    source: RestSource


@dataclass(frozen=True)
class RestPool:
    """Equivalente al pool de una BBDD para una fuente REST (no hay conexiones que reutilizar)."""

    params: RestParams

    @property
    def source(self) -> RestSource:
        return self.params.source


def connection_params(
    box: SecretBox, connection: DbConnection, settings: ConnectionsSettings
) -> ConnectionParams:
    if connection.credential is None:
        raise MissingCredentialError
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
) -> ConnectionPool | RestPool:
    """Pool de ``connection`` (se sustituye si han cambiado sus parámetros)."""
    if connection.server.engine == ServerEngine.REST:
        timeout = connection.query_timeout_seconds or settings.query_timeout_seconds
        source = rest_source_for(
            box, connection.server, connection.credential, timeout_seconds=timeout
        )
        return RestPool(RestParams(ServerEngine.REST, source))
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
        key = credential.private_key_encrypted
        if key is not None and box.needs_rotation(key):
            credential.private_key_encrypted = encrypt_private_key(
                box, box.decrypt(key, PRIVATE_KEY_PURPOSE)
            )
            rotated += 1
    return rotated
