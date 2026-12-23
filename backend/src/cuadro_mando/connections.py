"""Servicio de conexiones: parámetros de conexión a partir de la configuración y secretos."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.connectors import ConnectionParams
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
    )


def connection_params(
    box: SecretBox, connection: DbConnection, *, timeout_seconds: int
) -> ConnectionParams:
    return params_for(
        box,
        connection.server,
        connection.credential,
        schema=connection.default_schema,
        timeout_seconds=timeout_seconds,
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
