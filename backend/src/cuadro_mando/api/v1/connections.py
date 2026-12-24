"""Servidores, credenciales y conexiones a fuentes de datos (permiso ``connections.manage``).

Las contraseñas se guardan cifradas y nunca salen por la API. Quien puede crear consultas ve la
lista reducida de conexiones activas (``GET /connections/available``) para elegir una.
"""

from __future__ import annotations

import datetime as dt
import ssl
from http import HTTPStatus
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

import structlog
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import AppError, ConflictError, ErrorResponse, NotFoundError
from cuadro_mando.api.v1.schemas import StepOut
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType, AuditResult
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.connections import (
    PASSWORD_PURPOSE,
    encrypt_password,
    encrypt_private_key,
    params_for,
    private_key_of,
    rest_source_for,
)
from cuadro_mando.connectors import DEFAULT_PORTS, ConnectionParams
from cuadro_mando.connectors.rest import RestAuth, RestSource
from cuadro_mando.crypto import SecretBox
from cuadro_mando.db.base import Base
from cuadro_mando.db.models import (
    CredentialKind,
    DbConnection,
    DbCredential,
    DbServer,
    DeliveryTarget,
    SavedQuery,
    ServerEngine,
    TlsMode,
)
from cuadro_mando.deliveries.sftp import load_key
from cuadro_mando.diagnostics import StepStatus
from cuadro_mando.diagnostics.databases import ProbeResult, diagnose_server, probe_connection
from cuadro_mando.diagnostics.rest import probe_rest

log = structlog.get_logger(__name__)
router = APIRouter(
    tags=["conexiones"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)

ConnectionsAdmin = Annotated[Principal, require(Permission.CONNECTIONS_MANAGE)]
ConnectionsReader = Annotated[
    Principal, require(Permission.CONNECTIONS_MANAGE, Permission.QUERIES_CREATE, any_of=True)
]

Name = Field(min_length=1, max_length=100)
Description = Field(max_length=500)
Host = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9._:\-\[\]]+$")
Port = Field(ge=1, le=65535)
# Identificador sin espacios ni comillas: se pasa al driver (p. ej. search_path de PostgreSQL).
Schema = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z_][A-Za-z0-9_$#]*$")
DbUsername = Field(min_length=1, max_length=128)
DbPassword = Field(min_length=1, max_length=256)
CaCert = Field(max_length=65536)
MaxConcurrency = Field(ge=1, le=100, description="Consultas simultáneas como máximo.")
QueryTimeout = Field(ge=1, le=86400, description="Segundos como máximo por consulta.")
MaxRows = Field(ge=1, le=1_000_000_000, description="Filas como máximo por resultado.")


def _check_ca(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    try:
        ssl.create_default_context(cadata=value)
    except (ssl.SSLError, ValueError) as exc:
        raise ValueError("La CA no es un certificado PEM válido") from exc
    return value.strip() + "\n"


# --- Fuentes REST -------------------------------------------------------------------------------

BaseUrl = Field(min_length=8, max_length=2000, description="REST: URL base (http o https).")
HttpUrl = Field(min_length=8, max_length=2000, pattern=r"^https?://\S+$")
HeaderName = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")


class RestOptions(BaseModel):
    """Opciones de un servidor REST. La credencial de la conexión lleva el usuario (o client_id) y
    el secreto (contraseña, token o clave)."""

    auth: RestAuth = RestAuth.NONE
    api_key_name: Annotated[str, HeaderName] | None = Field(
        default=None, description="Cabecera o parámetro con la clave (`api_key`)."
    )
    api_key_in: Literal["header", "query"] = "header"
    token_url: Annotated[str, HttpUrl] | None = Field(
        default=None, description="URL del token (`oauth2`)."
    )
    scope: Annotated[str, Field(max_length=500)] | None = None
    headers: dict[Annotated[str, HeaderName], Annotated[str, Field(max_length=2000)]] = Field(
        default_factory=dict, max_length=30, description="Cabeceras fijas de todas las peticiones."
    )
    proxy: Annotated[str, Field(max_length=500, pattern=r"^(https?|socks5h?)://\S+$")] | None = (
        Field(default=None, description="Proxy de esta fuente (sin él, el del entorno).")
    )
    check_path: Annotated[str, Field(max_length=500)] = Field(
        default="", description="Ruta que se pide al probar la fuente."
    )

    @model_validator(mode="after")
    def _required(self) -> Self:
        if self.auth == RestAuth.OAUTH2 and not self.token_url:
            raise ValueError("OAuth2 necesita la URL del token")
        if self.auth == RestAuth.API_KEY and not self.api_key_name:
            raise ValueError("Indica la cabecera o el parámetro de la clave")
        return self


def _check_base_url(value: str | None) -> str | None:
    if value is None:
        return None
    url = urlsplit(value.strip())
    if url.scheme not in {"http", "https"} or not url.hostname:
        raise ValueError("La URL base debe empezar por http:// o https://")
    if url.username or url.password:
        raise ValueError("Las credenciales van en la credencial de la conexión, no en la URL")
    return value.strip()


def rest_target(base_url: str, tls_mode: TlsMode) -> tuple[str, int, TlsMode]:
    """Host, puerto y modo TLS de una URL base (con https, TLS siempre)."""
    url = urlsplit(base_url)
    https = url.scheme == "https"
    tls = (
        (tls_mode if tls_mode != TlsMode.DISABLE else TlsMode.VERIFY) if https else TlsMode.DISABLE
    )
    return url.hostname or "", url.port or (443 if https else 80), tls


def _sql_fields(engine: ServerEngine, host: str | None, database: str | None) -> None:
    if engine != ServerEngine.REST and (not host or not database):
        raise ValueError("Un servidor de BBDD necesita host y BBDD")


# --- Servidores --------------------------------------------------------------------------------


class ServerCreate(BaseModel):
    name: Annotated[str, Name]
    description: Annotated[str, Description] | None = None
    engine: ServerEngine
    host: Annotated[str, Host] | None = Field(default=None, description="BBDD: obligatorio.")
    port: Annotated[int, Port] | None = Field(
        default=None, description="Por defecto, el del motor."
    )
    database: Annotated[str, Field(min_length=1, max_length=128)] | None = Field(
        default=None,
        description="BBDD (PostgreSQL, MySQL) o nombre de servicio o SID (Oracle). Obligatoria.",
    )
    use_sid: bool = Field(
        default=False, description="Oracle: «database» es un SID en lugar de un nombre de servicio."
    )
    tls_mode: TlsMode = TlsMode.DISABLE
    ca_cert: Annotated[str, CaCert] | None = Field(
        default=None, description="CA en PEM; sin ella se usan las del sistema."
    )
    base_url: Annotated[str, BaseUrl] | None = None
    rest: RestOptions | None = Field(default=None, description="REST: autenticación y opciones.")

    _ca = field_validator("ca_cert")(_check_ca)
    _url = field_validator("base_url")(_check_base_url)

    @model_validator(mode="after")
    def _by_engine(self) -> Self:
        if self.engine == ServerEngine.REST and not self.base_url:
            raise ValueError("Una fuente REST necesita la URL base")
        _sql_fields(self.engine, self.host, self.database)
        return self


class ServerUpdate(BaseModel):
    name: Annotated[str, Name] | None = None
    description: Annotated[str, Description] | None = None
    engine: ServerEngine | None = None
    host: Annotated[str, Host] | None = None
    port: Annotated[int, Port] | None = None
    database: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    use_sid: bool | None = None
    tls_mode: TlsMode | None = None
    ca_cert: Annotated[str, CaCert] | None = None
    base_url: Annotated[str, BaseUrl] | None = None
    rest: RestOptions | None = None

    _ca = field_validator("ca_cert")(_check_ca)
    _url = field_validator("base_url")(_check_base_url)


class ServerOut(BaseModel):
    id: int
    name: str
    description: str | None
    engine: ServerEngine
    host: str
    port: int
    database: str
    use_sid: bool
    tls_mode: TlsMode
    ca_cert: str | None
    base_url: str | None = None
    rest: RestOptions | None = None
    insecure: bool = Field(description="TLS sin verificar el certificado.")
    connection_count: int
    updated_at: dt.datetime

    @classmethod
    def of(cls, server: DbServer, connection_count: int) -> ServerOut:
        return cls(
            id=server.id,
            name=server.name,
            description=server.description,
            engine=ServerEngine(server.engine),
            host=server.host,
            port=server.port,
            database=server.database,
            use_sid=server.use_sid,
            tls_mode=TlsMode(server.tls_mode),
            ca_cert=server.ca_cert,
            base_url=server.base_url,
            rest=RestOptions.model_validate(server.rest_options) if server.rest_options else None,
            insecure=server.tls_mode == TlsMode.REQUIRE,
            connection_count=connection_count,
            updated_at=server.updated_at,
        )


# --- Credenciales ------------------------------------------------------------------------------


PrivateKey = Field(min_length=1, max_length=16384)


def _check_private_key(key: str | None, passphrase: str | None) -> None:
    if key is not None:
        try:
            load_key(key, passphrase)
        except ValueError as exc:
            raise InvalidCredentialError(str(exc)) from exc


class CredentialCreate(BaseModel):
    name: Annotated[str, Name]
    description: Annotated[str, Description] | None = None
    kind: CredentialKind = Field(
        default=CredentialKind.PASSWORD,
        description="«password» (usuario y contraseña) o «ssh_key» (clave privada SSH, solo para "
        "destinos SFTP).",
    )
    username: Annotated[str, DbUsername]
    password: Annotated[str, DbPassword] | None = Field(
        default=None,
        description="Obligatoria con «password»; con «ssh_key», la frase de paso de la clave (si "
        "la tiene).",
    )
    private_key: Annotated[str, PrivateKey] | None = Field(
        default=None,
        description="Con «ssh_key»: la clave privada (OpenSSH, PEM o PKCS#8). No se vuelve a "
        "mostrar.",
    )

    @model_validator(mode="after")
    def _by_kind(self) -> Self:
        if self.kind == CredentialKind.PASSWORD:
            if not self.password:
                raise ValueError("Falta la contraseña")
            if self.private_key:
                raise ValueError("Una credencial de contraseña no lleva clave privada")
        elif not self.private_key:
            raise ValueError("Falta la clave privada")
        return self


class CredentialUpdate(BaseModel):
    name: Annotated[str, Name] | None = None
    description: Annotated[str, Description] | None = None
    username: Annotated[str, DbUsername] | None = None
    password: Annotated[str, DbPassword] | None = Field(
        default=None,
        description="Sin valor se mantiene la actual. En una clave SSH, la frase de paso.",
    )
    private_key: Annotated[str, PrivateKey] | None = Field(
        default=None, description="Solo en «ssh_key». Sin valor se mantiene la actual."
    )
    clear_passphrase: bool = Field(
        default=False, description="Solo en «ssh_key»: la clave nueva no tiene frase de paso."
    )


class CredentialOut(BaseModel):
    id: int
    name: str
    description: str | None
    kind: CredentialKind
    username: str
    connection_count: int
    target_count: int = Field(description="Destinos de envíos que la usan.")
    needs_rotation: bool = Field(description="Cifrada con una clave maestra anterior.")
    updated_at: dt.datetime

    @classmethod
    def of(cls, credential: DbCredential, db: Session, box: SecretBox) -> CredentialOut:
        def count(column: Any) -> int:
            return db.scalar(select(func.count()).where(column == credential.id)) or 0

        return cls(
            id=credential.id,
            name=credential.name,
            description=credential.description,
            kind=CredentialKind(credential.kind),
            username=credential.username,
            connection_count=count(DbConnection.credential_id),
            target_count=count(DeliveryTarget.credential_id),
            needs_rotation=box.configured
            and any(
                box.needs_rotation(secret)
                for secret in (credential.password_encrypted, credential.private_key_encrypted)
                if secret is not None
            ),
            updated_at=credential.updated_at,
        )


# --- Conexiones --------------------------------------------------------------------------------


class ConnectionCreate(BaseModel):
    name: Annotated[str, Name]
    description: Annotated[str, Description] | None = None
    server_id: int
    credential_id: int | None = Field(
        default=None, description="Solo vacía en REST sin autenticación."
    )
    default_schema: Annotated[str, Schema] | None = None
    is_active: bool = True
    max_concurrency: Annotated[int, MaxConcurrency] | None = None
    query_timeout_seconds: Annotated[int, QueryTimeout] | None = None
    max_rows: Annotated[int, MaxRows] | None = None


class ConnectionUpdate(BaseModel):
    name: Annotated[str, Name] | None = None
    description: Annotated[str, Description] | None = None
    server_id: int | None = None
    credential_id: int | None = None
    default_schema: Annotated[str, Schema] | None = None
    is_active: bool | None = None
    max_concurrency: Annotated[int, MaxConcurrency] | None = None
    query_timeout_seconds: Annotated[int, QueryTimeout] | None = None
    max_rows: Annotated[int, MaxRows] | None = None


class ServerRef(BaseModel):
    id: int
    name: str
    engine: ServerEngine
    host: str
    port: int
    database: str
    tls_mode: TlsMode
    base_url: str | None = None


class CredentialRef(BaseModel):
    id: int
    name: str
    username: str


class ConnectionOut(BaseModel):
    id: int
    name: str
    description: str | None
    server: ServerRef
    credential: CredentialRef | None
    default_schema: str | None
    is_active: bool
    max_concurrency: int | None
    query_timeout_seconds: int | None
    max_rows: int | None
    updated_at: dt.datetime

    @classmethod
    def of(cls, connection: DbConnection) -> ConnectionOut:
        s, c = connection.server, connection.credential
        return cls(
            id=connection.id,
            name=connection.name,
            description=connection.description,
            server=ServerRef(
                id=s.id,
                name=s.name,
                engine=ServerEngine(s.engine),
                host=s.host,
                port=s.port,
                database=s.database,
                tls_mode=TlsMode(s.tls_mode),
                base_url=s.base_url,
            ),
            credential=CredentialRef(id=c.id, name=c.name, username=c.username) if c else None,
            default_schema=connection.default_schema,
            is_active=connection.is_active,
            max_concurrency=connection.max_concurrency,
            query_timeout_seconds=connection.query_timeout_seconds,
            max_rows=connection.max_rows,
            updated_at=connection.updated_at,
        )


class ConnectionSummary(BaseModel):
    id: int
    name: str
    description: str | None
    engine: ServerEngine
    default_schema: str | None


class ConnectionTest(BaseModel):
    server_id: int
    credential_id: int | None = None
    default_schema: Annotated[str, Schema] | None = None


class ConnectionTestResult(BaseModel):
    ok: bool
    duration_ms: int
    server_version: str | None
    error: str | None
    hint: str | None = Field(default=None, description="Pista del primer paso que falla.")
    steps: list[StepOut] = Field(default=[], description="Pasos de la prueba, en orden.")

    @classmethod
    def of(cls, result: ProbeResult) -> ConnectionTestResult:
        return cls(
            ok=result.ok,
            duration_ms=result.duration_ms,
            server_version=result.server_version,
            error=result.error,
            hint=result.hint,
            steps=[StepOut.of(s) for s in result.steps],
        )


class ServerTest(BaseModel):
    """Datos de un servidor para probarlo sin guardarlo."""

    engine: ServerEngine
    host: Annotated[str, Host] | None = None
    port: Annotated[int, Port] | None = None
    database: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    use_sid: bool = False
    tls_mode: TlsMode = TlsMode.DISABLE
    ca_cert: Annotated[str, CaCert] | None = None
    base_url: Annotated[str, BaseUrl] | None = None
    rest: RestOptions | None = None

    _ca = field_validator("ca_cert")(_check_ca)
    _url = field_validator("base_url")(_check_base_url)

    @model_validator(mode="after")
    def _by_engine(self) -> Self:
        if self.engine == ServerEngine.REST and not self.base_url:
            raise ValueError("Una fuente REST necesita la URL base")
        _sql_fields(self.engine, self.host, self.database)
        return self


class ServerTestResult(BaseModel):
    ok: bool
    duration_ms: int
    steps: list[StepOut]


# --- Utilidades --------------------------------------------------------------------------------


def _box(request: Request) -> SecretBox:
    box: SecretBox = request.app.state.secret_box
    return box


def _get[T: Base](db: Session, model: type[T], object_id: int, message: str) -> T:
    obj = db.get(model, object_id)
    if obj is None:
        raise NotFoundError(message)
    return obj


def _server(db: Session, server_id: int) -> DbServer:
    return _get(db, DbServer, server_id, "El servidor no existe")


def _credential(db: Session, credential_id: int) -> DbCredential:
    return _get(db, DbCredential, credential_id, "La credencial no existe")


def _optional_credential(db: Session, credential_id: int | None) -> DbCredential | None:
    return None if credential_id is None else _credential(db, credential_id)


def _connection(db: Session, connection_id: int) -> DbConnection:
    return _get(db, DbConnection, connection_id, "La conexión no existe")


def _ensure_name_free(
    db: Session, model: type[DbServer | DbCredential | DbConnection], name: str, exclude: int | None
) -> None:
    stmt = select(model.id).where(func.lower(model.name) == name.strip().lower())
    if exclude is not None:
        stmt = stmt.where(model.id != exclude)
    if db.scalar(stmt) is not None:
        raise ConflictError("Ya existe otro elemento con ese nombre", code="name_taken")


def _usage(db: Session, column: Any) -> dict[int, int]:
    rows = db.execute(select(column, func.count()).group_by(column))
    return dict(rows.all())


def _ensure_unused(db: Session, column: Any, object_id: int, what: str) -> None:
    if db.scalar(select(func.count()).where(column == object_id)):
        raise ConflictError(f"{what} lo usa alguna conexión", code="in_use")


def _audit(  # noqa: PLR0917 (datos del evento)
    audit: AuditDep,
    action: AuditAction,
    actor: Principal,
    object_type: AuditObjectType,
    obj: DbServer | DbCredential | DbConnection,
    detail: dict[str, Any] | None = None,
    *,
    result: AuditResult = AuditResult.SUCCESS,
) -> None:
    audit(
        action,
        actor.user,
        object_type=object_type,
        object_id=obj.id,
        object_name=obj.name,
        detail=detail,
        result=result,
    )


class InvalidServerError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_server"


class InvalidCredentialError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_credential"


class CredentialRequiredError(ConflictError):
    def __init__(self) -> None:
        super().__init__(
            "La conexión necesita una credencial (solo una fuente REST sin autenticación puede "
            "no tenerla)",
            code="credential_required",
        )


def _ensure_credential(server: DbServer, credential: DbCredential | None) -> None:
    rest_without_auth = server.engine == ServerEngine.REST and (
        (server.rest_options or {}).get("auth", RestAuth.NONE) == RestAuth.NONE
    )
    if credential is None and not rest_without_auth:
        raise CredentialRequiredError
    if credential is not None and credential.kind == CredentialKind.SSH_KEY:
        raise ConflictError(
            f"La credencial «{credential.name}» es una clave SSH: solo sirve para destinos SFTP",
            code="credential_kind",
        )


def _run_test(
    box: SecretBox,
    settings: SettingsDep,
    server: DbServer,
    credential: DbCredential | None,
    schema: str | None,
) -> ProbeResult:
    timeout = settings.connections.test_timeout_seconds
    _ensure_credential(server, credential)
    if server.engine == ServerEngine.REST:
        source = rest_source_for(box, server, credential, timeout_seconds=timeout)
        return probe_rest(source, (server.rest_options or {}).get("check_path") or "")
    assert credential is not None  # noqa: S101 (lo garantiza _ensure_credential)
    params = params_for(
        box,
        server,
        credential,
        schema=schema,
        timeout_seconds=timeout,
        query_timeout_seconds=timeout,
    )
    return probe_connection(params)


def _test_server(settings: SettingsDep, body: ServerTest) -> ServerTestResult:
    timeout = settings.connections.test_timeout_seconds
    if body.engine == ServerEngine.REST:
        assert body.base_url is not None  # noqa: S101 (lo exige ServerTest)
        options = body.rest or RestOptions()
        source = RestSource(
            body.base_url,
            headers=options.headers,
            proxy=options.proxy,
            tls_verify=rest_target(body.base_url, body.tls_mode)[2] != TlsMode.REQUIRE,
            ca_cert=body.ca_cert,
            timeout_seconds=timeout,
        )
        probe = probe_rest(source, options.check_path, with_credentials=False)
        return ServerTestResult(
            ok=probe.ok, duration_ms=probe.duration_ms, steps=[StepOut.of(s) for s in probe.steps]
        )
    assert body.host is not None  # noqa: S101 (lo exige ServerTest)
    assert body.database is not None  # noqa: S101
    params = ConnectionParams(
        engine=body.engine,
        host=body.host.strip(),
        port=body.port or DEFAULT_PORTS[body.engine],
        database=body.database.strip(),
        username="",
        password="",
        tls_mode=body.tls_mode,
        ca_cert=body.ca_cert,
        timeout_seconds=timeout,
        use_sid=body.use_sid and body.engine == ServerEngine.ORACLE,
    )
    diagnosis = diagnose_server(params, timeout)
    return ServerTestResult(
        ok=diagnosis.ok,
        duration_ms=diagnosis.duration_ms,
        steps=[StepOut.of(step) for step in diagnosis.steps],
    )


def _test_detail(result: ServerTestResult) -> dict[str, Any] | None:
    failed = next((s for s in result.steps if s.status == StepStatus.FAILED), None)
    return {"step": failed.key, "error": failed.message} if failed else None


# --- Servidores --------------------------------------------------------------------------------


@router.get("/db-servers", response_model=list[ServerOut], summary="Listar servidores")
def list_servers(db: SessionDep, _: ConnectionsAdmin) -> list[ServerOut]:
    usage = _usage(db, DbConnection.server_id)
    servers = db.scalars(select(DbServer).order_by(DbServer.name))
    return [ServerOut.of(s, usage.get(s.id, 0)) for s in servers]


@router.post(
    "/db-servers",
    response_model=ServerOut,
    status_code=HTTPStatus.CREATED,
    summary="Crear un servidor",
    responses={409: {"model": ErrorResponse}},
)
def create_server(
    body: ServerCreate, db: SessionDep, actor: ConnectionsAdmin, audit: AuditDep
) -> ServerOut:
    _ensure_name_free(db, DbServer, body.name, None)
    if body.engine == ServerEngine.REST:
        assert body.base_url is not None  # noqa: S101 (lo exige ServerCreate)
        host, port, tls_mode = rest_target(body.base_url, body.tls_mode)
        server = DbServer(
            name=body.name.strip(),
            description=body.description or None,
            engine=body.engine,
            host=host,
            port=port,
            database="-",
            tls_mode=tls_mode,
            ca_cert=body.ca_cert,
            base_url=body.base_url,
            rest_options=(body.rest or RestOptions()).model_dump(),
        )
    else:
        server = DbServer(
            name=body.name.strip(),
            description=body.description or None,
            engine=body.engine,
            host=body.host,
            port=body.port or DEFAULT_PORTS[body.engine],
            database=body.database,
            use_sid=body.use_sid and body.engine == ServerEngine.ORACLE,
            tls_mode=body.tls_mode,
            ca_cert=body.ca_cert,
        )
    db.add(server)
    db.flush()
    _audit(
        audit,
        AuditAction.DB_SERVER_CREATE,
        actor,
        AuditObjectType.DB_SERVER,
        server,
        {"engine": server.engine, "host": server.host, "tls_mode": server.tls_mode},
    )
    return ServerOut.of(server, 0)


_SERVER_TEST_DESCRIPTION = (
    "Sin credencial: resolución del nombre, conexión TCP, TLS (con el certificado) y que al "
    "otro lado haya el motor indicado. En Oracle se comprueba si el valor existe como nombre "
    "de servicio o como SID (con un acceso de un usuario inexistente) y se sugiere el otro si "
    "procede. Responde 200 aunque falle: el resultado está en `steps`."
)


@router.post(
    "/db-servers/test",
    response_model=ServerTestResult,
    summary="Probar un servidor sin guardarlo",
    description=_SERVER_TEST_DESCRIPTION,
)
def test_unsaved_server(
    body: ServerTest, settings: SettingsDep, actor: ConnectionsAdmin, audit: AuditDep
) -> ServerTestResult:
    result = _test_server(settings, body)
    audit(
        AuditAction.DB_SERVER_TEST,
        actor.user,
        result=AuditResult.SUCCESS if result.ok else AuditResult.FAILURE,
        detail={"engine": body.engine, "host": body.host, **(_test_detail(result) or {})},
    )
    return result


@router.post(
    "/db-servers/{server_id}/test",
    response_model=ServerTestResult,
    summary="Probar un servidor",
    description=_SERVER_TEST_DESCRIPTION,
)
def test_saved_server(
    server_id: int, db: SessionDep, settings: SettingsDep, actor: ConnectionsAdmin, audit: AuditDep
) -> ServerTestResult:
    server = _server(db, server_id)
    result = _test_server(
        settings,
        ServerTest(
            engine=ServerEngine(server.engine),
            host=server.host,
            port=server.port,
            database=server.database,
            use_sid=server.use_sid,
            tls_mode=TlsMode(server.tls_mode),
            ca_cert=server.ca_cert,
            base_url=server.base_url,
            rest=RestOptions.model_validate(server.rest_options) if server.rest_options else None,
        ),
    )
    _audit(
        audit,
        AuditAction.DB_SERVER_TEST,
        actor,
        AuditObjectType.DB_SERVER,
        server,
        _test_detail(result),
        result=AuditResult.SUCCESS if result.ok else AuditResult.FAILURE,
    )
    log.info("servidor_probado", servidor=server.name, ok=result.ok)
    return result


@router.get("/db-servers/{server_id}", response_model=ServerOut, summary="Obtener un servidor")
def get_server(server_id: int, db: SessionDep, _: ConnectionsAdmin) -> ServerOut:
    server = _server(db, server_id)
    return ServerOut.of(server, _usage(db, DbConnection.server_id).get(server.id, 0))


@router.patch(
    "/db-servers/{server_id}",
    response_model=ServerOut,
    summary="Modificar un servidor",
    responses={409: {"model": ErrorResponse}},
)
def update_server(
    server_id: int, body: ServerUpdate, db: SessionDep, actor: ConnectionsAdmin, audit: AuditDep
) -> ServerOut:
    server = _server(db, server_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name") is not None:
        _ensure_name_free(db, DbServer, changes["name"], server.id)
        server.name = changes["name"].strip()
    if "description" in changes:
        server.description = changes["description"] or None
    for field in ("engine", "host", "port", "database", "use_sid", "tls_mode"):
        if changes.get(field) is not None:
            setattr(server, field, changes[field])
    server.use_sid = server.use_sid and server.engine == ServerEngine.ORACLE
    if "ca_cert" in changes:
        server.ca_cert = changes["ca_cert"]
    if changes.get("base_url") is not None:
        server.base_url = changes["base_url"]
    if body.rest is not None:
        server.rest_options = body.rest.model_dump()
    if server.engine == ServerEngine.REST:
        if not server.base_url:
            raise InvalidServerError("Una fuente REST necesita la URL base")
        server.host, server.port, tls_mode = rest_target(server.base_url, TlsMode(server.tls_mode))
        server.tls_mode = tls_mode
        server.database = "-"
        server.rest_options = server.rest_options or RestOptions().model_dump()
    else:
        server.base_url = server.rest_options = None
    db.flush()
    detail: dict[str, Any] = {"changes": sorted(changes)}
    if "tls_mode" in changes:
        detail["tls_mode"] = server.tls_mode
    _audit(audit, AuditAction.DB_SERVER_UPDATE, actor, AuditObjectType.DB_SERVER, server, detail)
    return ServerOut.of(server, _usage(db, DbConnection.server_id).get(server.id, 0))


@router.delete(
    "/db-servers/{server_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar un servidor",
    responses={409: {"model": ErrorResponse}},
)
def delete_server(server_id: int, db: SessionDep, actor: ConnectionsAdmin, audit: AuditDep) -> None:
    server = _server(db, server_id)
    _ensure_unused(db, DbConnection.server_id, server.id, "El servidor")
    _audit(audit, AuditAction.DB_SERVER_DELETE, actor, AuditObjectType.DB_SERVER, server)
    db.delete(server)


# --- Credenciales ------------------------------------------------------------------------------


@router.get("/db-credentials", response_model=list[CredentialOut], summary="Listar credenciales")
def list_credentials(request: Request, db: SessionDep, _: ConnectionsAdmin) -> list[CredentialOut]:
    credentials = db.scalars(select(DbCredential).order_by(DbCredential.name))
    return [CredentialOut.of(c, db, _box(request)) for c in credentials]


@router.post(
    "/db-credentials",
    response_model=CredentialOut,
    status_code=HTTPStatus.CREATED,
    summary="Crear una credencial",
    description="La contraseña se guarda cifrada y no se vuelve a mostrar.",
    responses={409: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def create_credential(
    request: Request,
    body: CredentialCreate,
    db: SessionDep,
    actor: ConnectionsAdmin,
    audit: AuditDep,
) -> CredentialOut:
    _ensure_name_free(db, DbCredential, body.name, None)
    _check_private_key(body.private_key, body.password)
    box = _box(request)
    credential = DbCredential(
        name=body.name.strip(),
        description=body.description or None,
        kind=body.kind,
        username=body.username,
        password_encrypted=encrypt_password(box, body.password or ""),
        private_key_encrypted=encrypt_private_key(box, body.private_key)
        if body.private_key
        else None,
    )
    db.add(credential)
    db.flush()
    _audit(
        audit,
        AuditAction.DB_CREDENTIAL_CREATE,
        actor,
        AuditObjectType.DB_CREDENTIAL,
        credential,
        {"username": credential.username, "kind": credential.kind},
    )
    return CredentialOut.of(credential, db, box)


@router.patch(
    "/db-credentials/{credential_id}",
    response_model=CredentialOut,
    summary="Modificar una credencial",
    responses={409: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def update_credential(  # noqa: PLR0917 (parámetros de ruta, cuerpo y dependencias)
    request: Request,
    credential_id: int,
    body: CredentialUpdate,
    db: SessionDep,
    actor: ConnectionsAdmin,
    audit: AuditDep,
) -> CredentialOut:
    credential = _credential(db, credential_id)
    box = _box(request)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name") is not None:
        _ensure_name_free(db, DbCredential, changes["name"], credential.id)
        credential.name = changes["name"].strip()
    if "description" in changes:
        credential.description = changes["description"] or None
    if changes.get("username") is not None:
        credential.username = changes["username"]
    ssh = credential.kind == CredentialKind.SSH_KEY
    if not ssh and (body.private_key or body.clear_passphrase):
        raise InvalidCredentialError("Una credencial de contraseña no lleva clave privada")
    if ssh and (body.private_key or body.password or body.clear_passphrase):
        # La clave y su frase de paso se comprueban juntas, con lo que no cambie.
        key = body.private_key or private_key_of(box, credential)
        if body.clear_passphrase:
            phrase = None
        elif body.password is not None:
            phrase = body.password
        else:
            phrase = box.decrypt(credential.password_encrypted, PASSWORD_PURPOSE) or None
        _check_private_key(key, phrase)
        if body.private_key:
            credential.private_key_encrypted = encrypt_private_key(box, body.private_key)
        credential.password_encrypted = encrypt_password(box, phrase or "")
    elif changes.get("password") is not None:
        credential.password_encrypted = encrypt_password(box, changes["password"])
    db.flush()
    _audit(
        audit,
        AuditAction.DB_CREDENTIAL_UPDATE,
        actor,
        AuditObjectType.DB_CREDENTIAL,
        credential,
        {"changes": sorted(k for k, v in changes.items() if v is not None or k == "description")},
    )
    return CredentialOut.of(credential, db, box)


@router.delete(
    "/db-credentials/{credential_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar una credencial",
    responses={409: {"model": ErrorResponse}},
)
def delete_credential(
    credential_id: int, db: SessionDep, actor: ConnectionsAdmin, audit: AuditDep
) -> None:
    credential = _credential(db, credential_id)
    _ensure_unused(db, DbConnection.credential_id, credential.id, "La credencial")
    if db.scalar(select(func.count()).where(DeliveryTarget.credential_id == credential.id)):
        raise ConflictError("La credencial la usa algún destino de envíos", code="in_use")
    _audit(
        audit, AuditAction.DB_CREDENTIAL_DELETE, actor, AuditObjectType.DB_CREDENTIAL, credential
    )
    db.delete(credential)


# --- Conexiones --------------------------------------------------------------------------------


@router.get("/connections", response_model=list[ConnectionOut], summary="Listar conexiones")
def list_connections(db: SessionDep, _: ConnectionsAdmin) -> list[ConnectionOut]:
    connections = db.scalars(select(DbConnection).order_by(DbConnection.name))
    return [ConnectionOut.of(c) for c in connections]


@router.get(
    "/connections/available",
    response_model=list[ConnectionSummary],
    summary="Conexiones activas para usar en consultas",
)
def available_connections(db: SessionDep, _: ConnectionsReader) -> list[ConnectionSummary]:
    connections = db.scalars(
        select(DbConnection).where(DbConnection.is_active).order_by(DbConnection.name)
    )
    return [
        ConnectionSummary(
            id=c.id,
            name=c.name,
            description=c.description,
            engine=ServerEngine(c.server.engine),
            default_schema=c.default_schema,
        )
        for c in connections
    ]


@router.post(
    "/connections/test",
    response_model=ConnectionTestResult,
    summary="Probar una conexión sin guardarla",
)
def test_unsaved_connection(  # noqa: PLR0917 (cuerpo y dependencias)
    request: Request,
    body: ConnectionTest,
    db: SessionDep,
    settings: SettingsDep,
    actor: ConnectionsAdmin,
    audit: AuditDep,
) -> ConnectionTestResult:
    server = _server(db, body.server_id)
    credential = _optional_credential(db, body.credential_id)
    result = _run_test(_box(request), settings, server, credential, body.default_schema)
    audit(
        AuditAction.CONNECTION_TEST,
        actor.user,
        result=AuditResult.SUCCESS if result.ok else AuditResult.FAILURE,
        detail={
            "server": server.name,
            "credential": credential.name if credential else None,
            "error": result.error,
        },
    )
    return ConnectionTestResult.of(result)


@router.post(
    "/connections",
    response_model=ConnectionOut,
    status_code=HTTPStatus.CREATED,
    summary="Crear una conexión",
    responses={409: {"model": ErrorResponse}},
)
def create_connection(
    body: ConnectionCreate, db: SessionDep, actor: ConnectionsAdmin, audit: AuditDep
) -> ConnectionOut:
    _ensure_name_free(db, DbConnection, body.name, None)
    server = _server(db, body.server_id)
    credential = _optional_credential(db, body.credential_id)
    _ensure_credential(server, credential)
    connection = DbConnection(
        name=body.name.strip(),
        description=body.description or None,
        server=server,
        credential=credential,
        default_schema=body.default_schema,
        is_active=body.is_active,
        max_concurrency=body.max_concurrency,
        query_timeout_seconds=body.query_timeout_seconds,
        max_rows=body.max_rows,
    )
    db.add(connection)
    db.flush()
    _audit(
        audit,
        AuditAction.CONNECTION_CREATE,
        actor,
        AuditObjectType.CONNECTION,
        connection,
        {
            "server": connection.server.name,
            "credential": connection.credential.name if connection.credential else None,
        },
    )
    return ConnectionOut.of(connection)


@router.get(
    "/connections/{connection_id}", response_model=ConnectionOut, summary="Obtener una conexión"
)
def get_connection(connection_id: int, db: SessionDep, _: ConnectionsAdmin) -> ConnectionOut:
    return ConnectionOut.of(_connection(db, connection_id))


@router.patch(
    "/connections/{connection_id}",
    response_model=ConnectionOut,
    summary="Modificar una conexión",
    responses={409: {"model": ErrorResponse}},
)
def update_connection(  # noqa: PLR0917 (parámetros de ruta, cuerpo y dependencias)
    request: Request,
    connection_id: int,
    body: ConnectionUpdate,
    db: SessionDep,
    actor: ConnectionsAdmin,
    audit: AuditDep,
) -> ConnectionOut:
    connection = _connection(db, connection_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name") is not None:
        _ensure_name_free(db, DbConnection, changes["name"], connection.id)
        connection.name = changes["name"].strip()
    if "description" in changes:
        connection.description = changes["description"] or None
    if changes.get("server_id") is not None:
        connection.server = _server(db, changes["server_id"])
    if "credential_id" in changes:
        connection.credential = _optional_credential(db, changes["credential_id"])
    _ensure_credential(connection.server, connection.credential)
    if "default_schema" in changes:
        connection.default_schema = changes["default_schema"]
    if changes.get("is_active") is not None:
        connection.is_active = changes["is_active"]
    for limit in ("max_concurrency", "query_timeout_seconds", "max_rows"):
        if limit in changes:
            setattr(connection, limit, changes[limit])
    db.flush()
    _audit(
        audit,
        AuditAction.CONNECTION_UPDATE,
        actor,
        AuditObjectType.CONNECTION,
        connection,
        {"changes": changes},
    )
    request.app.state.pools.discard(connection.id)
    return ConnectionOut.of(connection)


@router.delete(
    "/connections/{connection_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar una conexión",
)
def delete_connection(
    request: Request, connection_id: int, db: SessionDep, actor: ConnectionsAdmin, audit: AuditDep
) -> None:
    connection = _connection(db, connection_id)
    if db.scalar(select(func.count()).where(SavedQuery.connection_id == connection.id)):
        raise ConflictError("La conexión la usa alguna consulta", code="in_use")
    request.app.state.pools.discard(connection.id)
    _audit(audit, AuditAction.CONNECTION_DELETE, actor, AuditObjectType.CONNECTION, connection)
    db.delete(connection)


@router.post(
    "/connections/{connection_id}/test",
    response_model=ConnectionTestResult,
    summary="Probar una conexión",
    description="Prueba por pasos: los del servidor, autenticación, esquema por defecto y "
    "permisos de lectura. El primer error y su pista van en `error` y `hint`, y el detalle en "
    "`steps` (la respuesta es 200 aunque falle la conexión).",
)
def test_saved_connection(  # noqa: PLR0917 (parámetros de ruta y dependencias)
    request: Request,
    connection_id: int,
    db: SessionDep,
    settings: SettingsDep,
    actor: ConnectionsAdmin,
    audit: AuditDep,
) -> ConnectionTestResult:
    connection = _connection(db, connection_id)
    result = _run_test(
        _box(request), settings, connection.server, connection.credential, connection.default_schema
    )
    _audit(
        audit,
        AuditAction.CONNECTION_TEST,
        actor,
        AuditObjectType.CONNECTION,
        connection,
        {"error": result.error} if result.error else None,
        result=AuditResult.SUCCESS if result.ok else AuditResult.FAILURE,
    )
    log.info("conexion_probada", conexion=connection.name, ok=result.ok)
    return ConnectionTestResult.of(result)
