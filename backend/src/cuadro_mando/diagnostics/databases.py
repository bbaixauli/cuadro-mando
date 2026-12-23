"""Diagnóstico de servidores y conexiones de BBDD (PostgreSQL, Oracle, MariaDB/MySQL).

- **Servidor** (sin credencial): DNS, TCP, TLS y que al otro lado haya el motor esperado.
  PostgreSQL y MySQL se reconocen por el saludo de su protocolo. En Oracle se intenta un acceso
  con un usuario inexistente: si el servicio (o SID) existe, el servidor responde ``ORA-01017``;
  si no, el listener lo rechaza (``DPY-6001``/``DPY-6003``) y se prueba la otra forma para
  sugerirla.
- **Conexión** (con credencial): lo anterior, autenticación, esquema por defecto y lectura.
"""

from __future__ import annotations

import secrets
import socket
import struct
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

import oracledb

from cuadro_mando.connectors import ConnectionParams, DbApiConnection, connect, ssl_context
from cuadro_mando.connectors.errors import describe
from cuadro_mando.db.models import ServerEngine, TlsMode
from cuadro_mando.diagnostics import Diagnosis, Done, Step, StepFailed, StepStatus
from cuadro_mando.diagnostics.catalog import Kind, explain
from cuadro_mando.diagnostics.network import connect_tcp, resolve, tcp, tls

ENGINE_NAMES = {
    ServerEngine.POSTGRESQL: "PostgreSQL",
    ServerEngine.ORACLE: "Oracle",
    ServerEngine.MYSQL: "MariaDB / MySQL",
}
KINDS = {
    ServerEngine.POSTGRESQL: Kind.POSTGRESQL,
    ServerEngine.ORACLE: Kind.ORACLE,
    ServerEngine.MYSQL: Kind.MYSQL,
}
PROBE_USER = "cm_diagnostico"
"""Usuario inexistente con el que se comprueba un servicio Oracle sin credenciales."""

_PG_SSL_REQUEST = struct.pack("!II", 8, 80877103)
_MYSQL_CLIENT_SSL = 0x0800
_MYSQL_CLIENT_LONG_PASSWORD = 0x0001
_MYSQL_CLIENT_PROTOCOL_41 = 0x0200
_MYSQL_CLIENT_SECURE_CONNECTION = 0x8000
_MYSQL_PROTOCOL_10 = 10
_MYSQL_ERROR = 0xFF
_TNS_TYPES = {2: "ACCEPT", 4: "REFUSE", 5: "REDIRECT", 11: "RESEND", 12: "MARKER"}
_SNIFF_SECONDS = 1.0


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise StepFailed(
                "El servidor cerró la conexión sin responder.",
                "Puede que en ese puerto haya otro servicio o que un cortafuegos corte la "
                "conexión.",
            )
        data += chunk
    return data


# --- Qué hay en el puerto ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MysqlGreeting:
    version: str
    capabilities: int

    @property
    def mariadb(self) -> bool:
        return "mariadb" in self.version.lower()

    @property
    def tls(self) -> bool:
        return bool(self.capabilities & _MYSQL_CLIENT_SSL)


def _parse_mysql_greeting(payload: bytes) -> MysqlGreeting | None:
    if not payload or payload[0] != _MYSQL_PROTOCOL_10 or 0 not in payload[1:]:
        return None
    end = payload.index(0, 1)
    version = payload[1:end].decode("utf-8", "replace")
    pos = end + 1 + 4 + 8 + 1  # id de hilo, primera parte del reto y relleno
    capabilities = int.from_bytes(payload[pos : pos + 2], "little")
    if len(payload) >= pos + 7:
        capabilities |= int.from_bytes(payload[pos + 5 : pos + 7], "little") << 16
    return MysqlGreeting(version, capabilities)


def _mysql_error(payload: bytes) -> tuple[int, str]:
    code = int.from_bytes(payload[1:3], "little")
    text = payload[3:]
    if text.startswith(b"#"):
        text = text[6:]  # «#» y el SQLSTATE
    return code, text.decode("utf-8", "replace")


def _describe_bytes(data: bytes) -> str | None:  # noqa: PLR0911 (un caso por servicio)
    """Qué servicio parece haber según lo primero que envía o responde."""
    if len(data) > 4:  # noqa: PLR2004
        greeting = _parse_mysql_greeting(data[4:])
        if greeting:
            return f"un servidor MySQL/MariaDB ({greeting.version})"
        if data[4] == _MYSQL_ERROR:
            return "un servidor MySQL/MariaDB (que rechaza esta IP)"
    if data.startswith(b"SSH-"):
        return "un servidor SSH"
    if data.startswith(b"HTTP/"):
        return "un servidor web (HTTP)"
    if data[:1] in {b"S", b"N"} and len(data) == 1:
        return "un servidor PostgreSQL"
    if data[:2] == b"\x15\x03":
        return "un servicio con TLS (por ejemplo HTTPS o TCPS)"
    if len(data) >= 8 and data[4] in _TNS_TYPES:  # noqa: PLR2004 (cabecera TNS)
        return "un listener de Oracle (TNS)"
    return None


def guess_service(host: str, port: int, timeout: float) -> str | None:
    """Intenta reconocer el servicio del puerto: saludo espontáneo, PostgreSQL o HTTP."""
    probes: list[bytes | None] = [None, _PG_SSL_REQUEST, b"HEAD / HTTP/1.0\r\n\r\n"]
    for probe in probes:
        try:
            with connect_tcp(host, port, timeout) as sock:
                sock.settimeout(_SNIFF_SECONDS)
                if probe is not None:
                    sock.sendall(probe)
                data = sock.recv(512)
        except (OSError, StepFailed):
            continue
        if data and (found := _describe_bytes(data)):
            return found
    return None


def _not_this_engine(p: ConnectionParams, timeout: float, what: str) -> StepFailed:
    found = guess_service(p.host, p.port, timeout)
    expected = ENGINE_NAMES[p.engine]
    return StepFailed(
        f"No responde como {expected}: {what}."
        + (f" En {p.host}:{p.port} parece haber {found}." if found else ""),
        f"Revisa el motor y el puerto del servidor (por defecto, {_default_port(p.engine)}).",
        code="PROTOCOLO",
    )


def _default_port(engine: ServerEngine) -> int:
    return {ServerEngine.POSTGRESQL: 5432, ServerEngine.ORACLE: 1521, ServerEngine.MYSQL: 3306}[
        engine
    ]


# --- PostgreSQL ----------------------------------------------------------------------------


def _pg_ssl_answer(p: ConnectionParams, timeout: float) -> tuple[socket.socket, bytes]:
    sock = connect_tcp(p.host, p.port, timeout)
    try:
        sock.sendall(_PG_SSL_REQUEST)
        return sock, sock.recv(1)
    except OSError:
        sock.close()
        raise


def _pg_protocol(p: ConnectionParams, timeout: float) -> Done:
    sock, answer = _pg_ssl_answer(p, timeout)
    sock.close()
    if answer not in {b"S", b"N"}:
        raise _not_this_engine(p, timeout, "no contesta a la petición de TLS de PostgreSQL")
    supports_tls = answer == b"S"
    if p.tls_mode != TlsMode.DISABLE and not supports_tls:
        raise StepFailed(
            "PostgreSQL responde, pero no tiene TLS activado.",
            "Pon «Sin TLS» en el servidor o activa ssl en PostgreSQL.",
            code="SSL",
        )
    return Done(
        "PostgreSQL responde" + ("; admite TLS." if supports_tls else "; sin TLS."),
        detail={"tls": supports_tls},
    )


def _pg_tls_socket(p: ConnectionParams, timeout: float) -> socket.socket:
    sock, answer = _pg_ssl_answer(p, timeout)
    if answer != b"S":
        sock.close()
        raise StepFailed("El servidor no acepta TLS.")
    return sock


# --- MariaDB / MySQL -----------------------------------------------------------------------


def _mysql_greeting(sock: socket.socket, p: ConnectionParams, timeout: float) -> MysqlGreeting:
    try:
        header = _recv_exact(sock, 4)
        payload = _recv_exact(sock, int.from_bytes(header[:3], "little"))
    except TimeoutError as exc:
        raise _not_this_engine(p, timeout, "no envía el saludo de MySQL") from exc
    except StepFailed as exc:
        raise _not_this_engine(p, timeout, "cierra la conexión sin saludo de MySQL") from exc
    if payload[:1] == bytes([_MYSQL_ERROR]):
        code, text = _mysql_error(payload)
        found = explain(f"{code} {text}", Kind.MYSQL)
        raise StepFailed(
            f"MySQL/MariaDB rechaza la conexión: {code} {text}",
            found.hint if found else None,
            code=str(code),
        )
    greeting = _parse_mysql_greeting(payload)
    if greeting is None:
        raise _not_this_engine(p, timeout, "el saludo no es de MySQL")
    return greeting


def _mysql_protocol(p: ConnectionParams, timeout: float) -> Done:
    with connect_tcp(p.host, p.port, timeout) as sock:
        greeting = _mysql_greeting(sock, p, timeout)
    if p.tls_mode != TlsMode.DISABLE and not greeting.tls:
        raise StepFailed(
            f"{'MariaDB' if greeting.mariadb else 'MySQL'} {greeting.version} responde, pero "
            "no tiene TLS activado.",
            "Pon «Sin TLS» en el servidor o activa TLS en MySQL/MariaDB.",
            code="SSL",
        )
    return Done(
        f"{'MariaDB' if greeting.mariadb else 'MySQL'} {greeting.version} responde"
        + ("; admite TLS." if greeting.tls else "; sin TLS."),
        detail={"version": greeting.version, "tls": greeting.tls},
    )


def _mysql_tls_socket(p: ConnectionParams, timeout: float) -> socket.socket:
    sock = connect_tcp(p.host, p.port, timeout)
    try:
        greeting = _mysql_greeting(sock, p, timeout)
        flags = (
            _MYSQL_CLIENT_SSL
            | _MYSQL_CLIENT_LONG_PASSWORD
            | _MYSQL_CLIENT_PROTOCOL_41
            | _MYSQL_CLIENT_SECURE_CONNECTION
        ) & (greeting.capabilities | _MYSQL_CLIENT_SSL)
        payload = struct.pack("<IIB23x", flags, 1 << 24, 33)
        sock.sendall(len(payload).to_bytes(3, "little") + b"\x01" + payload)
    except BaseException:
        sock.close()
        raise
    return sock


# --- Oracle --------------------------------------------------------------------------------


def _oracle_try(p: ConnectionParams, timeout: float, *, use_sid: bool) -> str | None:
    """Acceso con un usuario inexistente: mensaje de error (``None`` no debería ocurrir)."""
    target = {"sid": p.database} if use_sid else {"service_name": p.database}
    tls_on = p.tls_mode != TlsMode.DISABLE
    try:
        conn = oracledb.connect(
            user=PROBE_USER,
            password=secrets.token_urlsafe(16),
            host=p.host,
            port=p.port,
            protocol="tcps" if tls_on else "tcp",
            tcp_connect_timeout=timeout,
            ssl_context=ssl_context(p.tls_mode, p.ca_cert),
            ssl_server_dn_match=p.tls_mode == TlsMode.VERIFY,
            **target,
        )
    except oracledb.Error as exc:
        return describe(exc)
    conn.close()
    return None


def _oracle_protocol(p: ConnectionParams, timeout: float) -> Done:
    what = "SID" if p.use_sid else "servicio"
    other = "nombre de servicio" if p.use_sid else "SID"
    message = _oracle_try(p, timeout, use_sid=p.use_sid)
    if message is None or "ORA-01017" in message:
        return Done(
            f"Oracle responde y el {what} «{p.database}» existe. (Se comprueba con un acceso "
            f"del usuario inexistente «{PROBE_USER}», que puede quedar en la auditoría de "
            "Oracle.)"
        )
    unknown = (
        ("DPY-6003" in message or "ORA-12505" in message)
        if p.use_sid
        else ("DPY-6001" in message or "ORA-12514" in message)
    )
    if unknown:
        alternative = _oracle_try(p, timeout, use_sid=not p.use_sid)
        if alternative is None or "ORA-01017" in alternative:
            raise StepFailed(
                f"«{p.database}» no es un {what} de este servidor, pero sí un {other}.",
                f"Elige «Conectar por: {other[0].upper() + other[1:]}» en el servidor.",
                code="ORA-12505" if p.use_sid else "ORA-12514",
            )
        found = explain(message, Kind.ORACLE)
        raise StepFailed(
            f"El listener no conoce el {what} «{p.database}» (tampoco como {other}). {message}",
            found.hint if found else None,
            code=found.code if found else None,
        )
    found = explain(message, Kind.ORACLE)
    if found is None or found.code in {"DPY-4011", "TCP-rechazada", "ORA-12541"}:
        raise _not_this_engine(p, timeout, message)
    raise StepFailed(message, found.hint, code=found.code)


# --- Diagnóstico ---------------------------------------------------------------------------

_PROTOCOL: dict[ServerEngine, Callable[[ConnectionParams, float], Done]] = {
    ServerEngine.POSTGRESQL: _pg_protocol,
    ServerEngine.MYSQL: _mysql_protocol,
    ServerEngine.ORACLE: _oracle_protocol,
}


def _tls_opener(p: ConnectionParams, timeout: float) -> Callable[[], socket.socket]:
    if p.engine == ServerEngine.POSTGRESQL:
        return lambda: _pg_tls_socket(p, timeout)
    if p.engine == ServerEngine.MYSQL:
        return lambda: _mysql_tls_socket(p, timeout)
    return lambda: connect_tcp(p.host, p.port, timeout)  # Oracle TCPS: TLS directo


def _server_steps(diagnosis: Diagnosis, p: ConnectionParams, timeout: float) -> None:
    engine = ENGINE_NAMES[p.engine]
    diagnosis.run("dns", "Resolución del nombre", lambda: resolve(p.host, p.port))
    diagnosis.run("tcp", "Conexión TCP", lambda: tcp(p.host, p.port, timeout))
    if p.engine == ServerEngine.ORACLE or p.tls_mode == TlsMode.DISABLE:
        # PostgreSQL y MySQL dicen en su saludo si admiten TLS: el protocolo va antes.
        diagnosis.run("protocol", f"Servidor {engine}", lambda: _PROTOCOL[p.engine](p, timeout))
    if p.tls_mode == TlsMode.DISABLE:
        diagnosis.skip("tls", "TLS", "Sin TLS.")
    else:
        if p.engine != ServerEngine.ORACLE:
            diagnosis.run("protocol", f"Servidor {engine}", lambda: _PROTOCOL[p.engine](p, timeout))
        context = ssl_context(p.tls_mode, p.ca_cert)
        assert context is not None  # noqa: S101 (TLS activado)
        diagnosis.run(
            "tls",
            "TLS",
            lambda: tls(
                _tls_opener(p, timeout), p.host, context, verify=p.tls_mode == TlsMode.VERIFY
            ),
        )
    if p.engine == ServerEngine.ORACLE and p.tls_mode != TlsMode.DISABLE:
        # En Oracle el protocolo va por TCPS: se ordena para que TLS se vea antes.
        order = {"dns": 0, "tcp": 1, "tls": 2, "protocol": 3}
        diagnosis.steps.sort(key=lambda s: order.get(s.key, 9))


def diagnose_server(p: ConnectionParams, timeout: float) -> Diagnosis:
    """Servidor sin credencial: DNS, TCP, TLS y motor (y servicio o SID en Oracle)."""
    diagnosis = Diagnosis(KINDS[p.engine])
    _server_steps(diagnosis, p, timeout)
    return diagnosis


# --- Conexión con credencial ---------------------------------------------------------------

_QUERIES: dict[ServerEngine, dict[str, str]] = {
    ServerEngine.POSTGRESQL: {
        "version": "SELECT version()",
        "current": "SELECT current_schema()",
        "exists": "SELECT count(*) FROM pg_namespace WHERE nspname = %s",
        "tables": "SELECT count(*) FROM information_schema.tables WHERE table_schema = %s",
    },
    ServerEngine.ORACLE: {
        "version": "SELECT banner FROM v$version WHERE ROWNUM = 1",
        "current": "SELECT sys_context('USERENV', 'CURRENT_SCHEMA') FROM dual",
        "exists": "SELECT count(*) FROM all_users WHERE username = UPPER(:1)",
        "tables": "SELECT count(*) FROM all_objects WHERE owner = UPPER(:1) "
        "AND object_type IN ('TABLE', 'VIEW')",
    },
    ServerEngine.MYSQL: {
        "version": "SELECT version()",
        "current": "SELECT DATABASE()",
        "exists": "SELECT count(*) FROM information_schema.schemata WHERE schema_name = %s",
        "tables": "SELECT count(*) FROM information_schema.tables WHERE table_schema = %s",
    },
}


def _scalar(conn: DbApiConnection, sql: str, *args: Any) -> Any:
    cursor = conn.cursor()
    try:
        cursor.execute(sql, args) if args else cursor.execute(sql)
        row = cursor.fetchone()
    finally:
        cursor.close()
    return row[0] if row else None


@dataclass(slots=True)
class _Session:
    conn: DbApiConnection | None = None
    schema: str | None = None
    version: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def diagnose_connection(p: ConnectionParams, timeout: float) -> tuple[Diagnosis, str | None]:
    """Conexión completa por pasos; devuelve también la versión del servidor si se obtiene."""
    diagnosis = Diagnosis(KINDS[p.engine])
    _server_steps(diagnosis, p, timeout)
    session = _Session()
    queries = _QUERIES[p.engine]

    def auth() -> Done:
        # Sin esquema: si no existe, que lo diga su propio paso y no parezca un fallo de acceso.
        conn = connect(replace(p, schema=None) if p.engine == ServerEngine.ORACLE else p)
        session.conn = conn
        session.version = str(_scalar(conn, queries["version"]) or "").splitlines()[0][:200]
        return Done(f"Acceso correcto como «{p.username}». {session.version}")

    def schema() -> Done:
        assert session.conn is not None  # noqa: S101
        if not p.schema:
            current = _scalar(session.conn, queries["current"])
            session.schema = str(current) if current else None
            return Done(f"Sin esquema por defecto: se usa «{session.schema or '—'}».")
        if not _scalar(session.conn, queries["exists"], p.schema):
            raise StepFailed(
                f"El esquema «{p.schema}» no existe o el usuario no puede verlo.",
                "Revisa el esquema por defecto de la conexión"
                + (
                    " (en Oracle, el usuario propietario)."
                    if p.engine == ServerEngine.ORACLE
                    else "."
                ),
                code="ESQUEMA",
            )
        session.schema = p.schema
        return Done(f"El esquema «{p.schema}» existe.")

    def read() -> Done:
        assert session.conn is not None  # noqa: S101
        if not session.schema:
            return Done("Sin esquema que revisar.")
        count = int(_scalar(session.conn, queries["tables"], session.schema) or 0)
        if count == 0:
            return Done(
                f"El usuario no ve ninguna tabla ni vista en «{session.schema}».",
                warning="Concede permisos de lectura (SELECT) sobre las tablas que se vayan a "
                "consultar, o revisa el esquema.",
            )
        return Done(f"El usuario ve {count} tablas y vistas en «{session.schema}».")

    try:
        diagnosis.run("auth", "Autenticación", auth)
        diagnosis.run("schema", "Esquema por defecto", schema)
        diagnosis.run("read", "Permisos de lectura", read)
    finally:
        if session.conn is not None:
            session.conn.close()
    return diagnosis, session.version


@dataclass(frozen=True, slots=True)
class ProbeResult:
    ok: bool
    duration_ms: int
    server_version: str | None = None
    error: str | None = None
    hint: str | None = None
    steps: list[Step] = field(default_factory=list)


def probe_connection(params: ConnectionParams) -> ProbeResult:
    """Prueba por pasos de una conexión; ``error`` y ``hint`` son los del primer fallo."""
    diagnosis, version = diagnose_connection(params, params.timeout_seconds)
    failure = diagnosis.failure
    return ProbeResult(
        ok=diagnosis.ok,
        duration_ms=diagnosis.duration_ms,
        server_version=version if diagnosis.ok else None,
        error=failure.message if failure else None,
        hint=failure.hint if failure else None,
        steps=diagnosis.steps,
    )


__all__ = [
    "ProbeResult",
    "StepStatus",
    "diagnose_connection",
    "diagnose_server",
    "guess_service",
    "probe_connection",
]
