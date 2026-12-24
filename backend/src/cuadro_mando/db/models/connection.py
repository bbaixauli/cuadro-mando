"""Conexiones a fuentes de datos: servidor + credencial (+ esquema por defecto)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin
from cuadro_mando.db.types import PortableJSON


class ServerEngine(StrEnum):
    POSTGRESQL = "postgresql"
    ORACLE = "oracle"
    MYSQL = "mysql"
    """MySQL y MariaDB."""
    REST = "rest"
    """Servicio REST (JSON, CSV o Excel): ver ``connectors.rest``."""


class TlsMode(StrEnum):
    DISABLE = "disable"
    REQUIRE = "require"
    """Cifrado sin verificar el certificado: solo para pruebas (se marca y se audita)."""
    VERIFY = "verify"
    """Cifrado verificando la CA y el nombre del servidor."""


class DbServer(IdMixin, TimestampMixin, Base):
    """Servidor de BBDD (motor, host, puerto, BBDD o servicio y TLS)."""

    __tablename__ = "db_server"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(String(500))
    engine: Mapped[str] = mapped_column(String(16))
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer)
    database: Mapped[str] = mapped_column(String(128))
    """BBDD (PostgreSQL, MySQL) o nombre de servicio o SID (Oracle)."""
    use_sid: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    """Oracle: ``database`` es un SID en lugar de un nombre de servicio."""
    tls_mode: Mapped[str] = mapped_column(String(16))
    ca_cert: Mapped[str | None] = mapped_column(Text)
    """CA en PEM para verificar el servidor; sin ella se usan las del sistema."""
    base_url: Mapped[str | None] = mapped_column(String(2000))
    """REST: URL base del servicio (``host`` y ``port`` salen de ella)."""
    rest_options: Mapped[dict[str, Any] | None] = mapped_column(PortableJSON())
    """REST: autenticación, cabeceras, proxy y ruta de prueba (ver ``api.v1.connections``)."""


class CredentialKind(StrEnum):
    PASSWORD = "password"  # noqa: S105 (tipo de credencial, no una contraseña)
    SSH_KEY = "ssh_key"
    """Clave privada SSH (destinos SFTP); la contraseña es su frase de paso, si la tiene."""


class DbCredential(IdMixin, TimestampMixin, Base):
    """Usuario y contraseña (o clave SSH), reutilizable en servidores y destinos de envíos."""

    __tablename__ = "db_credential"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(16), default=CredentialKind.PASSWORD)
    username: Mapped[str] = mapped_column(String(128))
    password_encrypted: Mapped[str] = mapped_column(String(1000))
    """Contraseña (o frase de paso de la clave) cifrada (``cuadro_mando.crypto``); nunca sale por
    la API. Vacía (cifrada) en una clave SSH sin frase de paso."""
    private_key_encrypted: Mapped[str | None] = mapped_column(Text)
    """Clave privada SSH (PEM u OpenSSH) cifrada; solo en las credenciales ``ssh_key``."""


class DbConnection(IdMixin, TimestampMixin, Base):
    """Conexión que usan las consultas: servidor + credencial + esquema por defecto."""

    __tablename__ = "db_connection"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(String(500))
    server_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("db_server.id"), index=True)
    credential_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("db_credential.id"), index=True
    )
    """Vacía solo en fuentes REST sin autenticación."""
    default_schema: Mapped[str | None] = mapped_column(String(128))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    max_concurrency: Mapped[int | None] = mapped_column(Integer)
    """Consultas simultáneas como máximo; sin valor, ``CM_CONNECTIONS__POOL_MAX_SIZE``."""
    query_timeout_seconds: Mapped[int | None] = mapped_column(Integer)
    max_rows: Mapped[int | None] = mapped_column(BigInteger)

    server: Mapped[DbServer] = relationship()
    credential: Mapped[DbCredential | None] = relationship()
