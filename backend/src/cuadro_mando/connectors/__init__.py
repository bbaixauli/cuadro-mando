"""Conectores a las fuentes de datos (PostgreSQL, Oracle, MySQL/MariaDB).

Este módulo abre conexiones DB-API con los parámetros de una conexión configurada (TLS y CA
incluidos) y las prueba. La ejecución de consultas (pools, lotes, Arrow) se construye encima.
"""

from __future__ import annotations

import os
import ssl
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import oracledb
import psycopg
import pymysql

from cuadro_mando.db.models import ServerEngine, TlsMode


class DbApiConnection(Protocol):
    def cursor(self) -> Any: ...
    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class ConnectionParams:
    engine: ServerEngine
    host: str
    port: int
    database: str
    username: str
    password: str
    tls_mode: TlsMode = TlsMode.DISABLE
    ca_cert: str | None = None
    schema: str | None = None
    timeout_seconds: int = 10
    """Tiempo máximo para conectar."""
    query_timeout_seconds: int = 300
    """Tiempo máximo de cada consulta (se puede bajar en cada ejecución)."""
    read_only: bool = True
    """Sesión de solo lectura en PostgreSQL y MySQL (en Oracle lo garantiza el usuario de BBDD)."""
    use_sid: bool = False
    """Oracle: ``database`` es un SID en lugar de un nombre de servicio."""

    def __repr__(self) -> str:  # sin la contraseña
        return (
            f"ConnectionParams({self.engine}://{self.username}@{self.host}:{self.port}/"
            f"{self.database}, sid={self.use_sid}, tls={self.tls_mode}, schema={self.schema})"
        )


@dataclass(frozen=True, slots=True)
class ProbeResult:
    ok: bool
    duration_ms: int
    server_version: str | None = None
    error: str | None = None


DEFAULT_PORTS = {ServerEngine.POSTGRESQL: 5432, ServerEngine.ORACLE: 1521, ServerEngine.MYSQL: 3306}


def ssl_context(tls_mode: TlsMode, ca_cert: str | None) -> ssl.SSLContext | None:
    """Contexto TLS: ``None`` sin TLS; con ``verify``, CA propia (PEM) o las del sistema."""
    if tls_mode == TlsMode.DISABLE:
        return None
    context = (
        ssl.create_default_context(cadata=ca_cert) if ca_cert else ssl.create_default_context()
    )
    if tls_mode == TlsMode.REQUIRE:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


@contextmanager
def _ca_file(ca_cert: str | None) -> Iterator[str | None]:
    """libpq solo acepta la CA como fichero: se escribe en uno temporal mientras se conecta."""
    if not ca_cert:
        yield None
        return
    fd, path = tempfile.mkstemp(prefix="cm-ca-", suffix=".pem")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(ca_cert)
        yield path
    finally:
        Path(path).unlink()


def _connect_postgresql(p: ConnectionParams) -> DbApiConnection:
    sslmode = {
        TlsMode.DISABLE: "disable",
        TlsMode.REQUIRE: "require",
        TlsMode.VERIFY: "verify-full",
    }
    options = f"-c statement_timeout={p.query_timeout_seconds * 1000}"
    if p.read_only:
        options += " -c default_transaction_read_only=on"
    if p.schema:
        options += f" -c search_path={p.schema}"
    with _ca_file(p.ca_cert) as ca_path:
        extra: dict[str, Any] = {}
        if p.tls_mode == TlsMode.VERIFY:
            extra["sslrootcert"] = ca_path or "system"
        return psycopg.connect(
            host=p.host,
            port=p.port,
            dbname=p.database,
            user=p.username,
            password=p.password,
            connect_timeout=p.timeout_seconds,
            sslmode=sslmode[p.tls_mode],
            options=options,
            application_name="cuadro-mando",
            autocommit=True,
            **extra,
        )


def _connect_oracle(p: ConnectionParams) -> DbApiConnection:
    tls = p.tls_mode != TlsMode.DISABLE
    conn = oracledb.connect(
        user=p.username,
        password=p.password,
        host=p.host,
        port=p.port,
        **({"sid": p.database} if p.use_sid else {"service_name": p.database}),
        protocol="tcps" if tls else "tcp",
        tcp_connect_timeout=p.timeout_seconds,
        ssl_context=ssl_context(p.tls_mode, p.ca_cert),
        ssl_server_dn_match=p.tls_mode == TlsMode.VERIFY,
    )
    conn.call_timeout = p.query_timeout_seconds * 1000
    if p.schema:
        conn.current_schema = p.schema
    return conn


def _connect_mysql(p: ConnectionParams) -> DbApiConnection:
    conn = pymysql.connect(
        host=p.host,
        port=p.port,
        user=p.username,
        password=p.password,
        database=p.schema or p.database,
        connect_timeout=p.timeout_seconds,
        # Margen sobre el tiempo máximo de consulta, que aplica el servidor (ver query.py).
        read_timeout=p.query_timeout_seconds + 30,
        write_timeout=p.query_timeout_seconds + 30,
        ssl=ssl_context(p.tls_mode, p.ca_cert),
        charset="utf8mb4",
        autocommit=True,
    )
    if p.read_only:
        with conn.cursor() as cursor:
            cursor.execute("SET SESSION TRANSACTION READ ONLY")
    return conn


_CONNECT = {
    ServerEngine.POSTGRESQL: _connect_postgresql,
    ServerEngine.ORACLE: _connect_oracle,
    ServerEngine.MYSQL: _connect_mysql,
}

_PING = {
    ServerEngine.POSTGRESQL: "SELECT version()",
    ServerEngine.ORACLE: "SELECT banner FROM v$version WHERE ROWNUM = 1",
    ServerEngine.MYSQL: "SELECT version()",
}


def connect(params: ConnectionParams) -> DbApiConnection:
    return _CONNECT[params.engine](params)


def _error_message(exc: Exception) -> str:
    message = str(exc).strip() or type(exc).__name__
    return message.splitlines()[0][:500]


def probe_connection(params: ConnectionParams) -> ProbeResult:
    """Conecta, ejecuta una consulta trivial y devuelve la versión del servidor o el error."""
    start = time.perf_counter()

    def elapsed() -> int:
        return round((time.perf_counter() - start) * 1000)

    try:
        conn = connect(params)
    except Exception as exc:
        return ProbeResult(ok=False, duration_ms=elapsed(), error=_error_message(exc))
    try:
        cursor = conn.cursor()
        try:
            cursor.execute(_PING[params.engine])
            row = cursor.fetchone()
        finally:
            cursor.close()
        version = str(row[0]).splitlines()[0][:200] if row else None
        return ProbeResult(ok=True, duration_ms=elapsed(), server_version=version)
    except Exception as exc:
        return ProbeResult(ok=False, duration_ms=elapsed(), error=_error_message(exc))
    finally:
        conn.close()
