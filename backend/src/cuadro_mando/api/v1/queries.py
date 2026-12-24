"""Consultas SQL: definición, validación y vista previa.

- Crear consultas exige ``queries.create``; verlas, modificarlas o borrarlas, el permiso por objeto
  correspondiente (``view``/``edit``), que el propietario tiene siempre.
- El SQL se valida con ``sqlglot`` (una única sentencia de lectura) y cada parámetro ``:nombre``
  debe estar declarado.
- La vista previa ejecuta contra la fuente leyendo pocas filas y con tiempo máximo. Para una
  consulta guardada exige ``edit`` sobre ella; para SQL suelto, ``queries.create``.
"""

from __future__ import annotations

import datetime as dt
from http import HTTPStatus
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import (
    AppError,
    ConflictError,
    ErrorResponse,
    ForbiddenError,
    NotFoundError,
)
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType, AuditResult
from cuadro_mando.auth.authz import accessible_object_ids, delete_object_grants, object_permissions
from cuadro_mando.auth.deps import CurrentPrincipal, require, require_object
from cuadro_mando.auth.permissions import (
    ObjectPermission,
    ObjectType,
    Permission,
    Principal,
)
from cuadro_mando.config import Settings
from cuadro_mando.connections import pool_for
from cuadro_mando.connectors.errors import ConnectionInactiveError, SourceError
from cuadro_mando.datasets.combined import ensure_not_combined
from cuadro_mando.datasets.retention import RetentionPolicy
from cuadro_mando.datasets.snapshots import delete_files, prune, retention_for
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import (
    Dataset,
    DbConnection,
    SavedQuery,
    SavedQueryVersion,
    ServerEngine,
)
from cuadro_mando.queries import versions
from cuadro_mando.queries.params import (
    ColumnMeta,
    Columns,
    ColumnType,
    ParameterBindingError,
    ParameterDef,
    Parameters,
    check_unique,
)
from cuadro_mando.queries.service import preview as run_preview
from cuadro_mando.queries.sql import SqlAnalysis, SqlIssue, analyze
from cuadro_mando.tables.choices import check_sources, load_parameters

log = structlog.get_logger(__name__)
router = APIRouter(
    prefix="/queries",
    tags=["consultas"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)

QueryCreator = Annotated[Principal, require(Permission.QUERIES_CREATE)]
QueryViewer = Annotated[
    Principal, require_object(ObjectType.QUERY, ObjectPermission.VIEW, "query_id")
]
QueryEditor = Annotated[
    Principal, require_object(ObjectType.QUERY, ObjectPermission.EDIT, "query_id")
]
QueryExecutor = Annotated[
    Principal, require_object(ObjectType.QUERY, ObjectPermission.EXECUTE, "query_id")
]

Name = Field(min_length=1, max_length=200)
Description = Field(max_length=1000)
SqlText = Field(min_length=1, max_length=200_000)


class InvalidSqlError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_sql"


class ConnectionMissingError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "connection_missing"


class InvalidParameterError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_parameter"


class _ParametersMixin(BaseModel):
    @field_validator("parameters", check_fields=False)
    @classmethod
    def _unique(cls, value: list[ParameterDef] | None) -> list[ParameterDef] | None:
        return None if value is None else check_unique(value)

    @field_validator("name", check_fields=False)
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            raise ValueError("El nombre no puede estar vacío")
        return value.strip()


OnDemandInterval = Field(
    ge=0, le=86_400, description="Segundos mínimos entre ejecuciones bajo demanda."
)


class QueryCreate(_ParametersMixin):
    name: Annotated[str, Name]
    description: Annotated[str, Description] | None = None
    connection_id: int
    sql: Annotated[str, SqlText]
    parameters: Parameters = []
    columns: Columns = []
    on_demand: bool = Field(
        default=False,
        description="Permite que quien tenga permiso de ejecución la lance contra la fuente.",
    )
    on_demand_interval: Annotated[int, OnDemandInterval] = 300


class RetentionIn(BaseModel):
    """Retención de los snapshots: ver ``cuadro_mando.datasets.retention``."""

    last: int = Field(ge=1, le=1000, description="Últimos snapshots correctos, siempre.")
    daily: int = Field(default=0, ge=0, le=3660, description="Días (el último de cada uno).")
    weekly: int = Field(default=0, ge=0, le=520, description="Semanas ISO (el último de cada).")
    monthly: int = Field(default=0, ge=0, le=1200, description="Meses (el último de cada uno).")

    def policy(self) -> RetentionPolicy:
        return RetentionPolicy(self.last, self.daily, self.weekly, self.monthly)

    @classmethod
    def of(cls, policy: RetentionPolicy) -> RetentionIn:
        return cls(**policy.to_json())


class RetentionOut(BaseModel):
    custom: bool
    """Si la consulta tiene retención propia (si no, usa la general)."""
    policy: RetentionIn
    """La que se aplica."""
    default: RetentionIn
    """La general (``CM_DATASETS__KEEP_SNAPSHOTS`` y ``CM_DATASETS__RETENTION_*``)."""


class QueryUpdate(_ParametersMixin):
    name: Annotated[str, Name] | None = None
    description: Annotated[str, Description] | None = None
    connection_id: int | None = None
    sql: Annotated[str, SqlText] | None = None
    parameters: Parameters | None = None
    columns: Columns | None = None
    on_demand: bool | None = None
    on_demand_interval: Annotated[int, OnDemandInterval] | None = None
    retention: RetentionIn | None = Field(
        default=None,
        description="Retención propia de los snapshots; `null` explícito vuelve a la general. "
        "No crea versión. Se aplica al momento.",
    )


class ConnectionRef(BaseModel):
    id: int
    name: str
    engine: ServerEngine


class OwnerRef(BaseModel):
    id: int
    username: str
    display_name: str | None


class QuerySummary(BaseModel):
    id: int
    name: str
    description: str | None
    connection: ConnectionRef
    owner: OwnerRef | None
    updated_at: dt.datetime
    permissions: list[ObjectPermission]
    """Permisos del usuario sobre la consulta."""


class QueryDetail(QuerySummary):
    version: int
    """Versión actual de la definición."""
    retention: RetentionOut
    sql: str
    parameters: list[ParameterDef]
    columns: list[ColumnMeta]
    on_demand: bool
    on_demand_interval: int
    dataset_id: int | None
    """Dataset con los snapshots de la consulta (``None`` si aún no se ha ejecutado)."""


class VersionConnectionRef(BaseModel):
    id: int
    name: str
    """Nombre de la conexión al guardar la versión."""
    exists: bool
    """Si la conexión sigue existiendo (si no, la versión no se puede restaurar)."""


class QueryVersionSummary(BaseModel):
    version: int
    created_at: dt.datetime
    created_by: str | None
    restored_from: int | None
    """Si se creó restaurando otra versión, su número."""
    changes: list[str]
    """Campos que cambian respecto a la versión anterior (vacío en la primera)."""
    current: bool


class QueryVersionDetail(QueryVersionSummary):
    name: str
    description: str | None
    connection: VersionConnectionRef
    sql: str
    parameters: list[dict[str, Any]]
    columns: list[dict[str, Any]]


class SqlIssueOut(BaseModel):
    message: str
    line: int | None
    column: int | None


class ValidateRequest(_ParametersMixin):
    connection_id: int
    sql: Annotated[str, SqlText]
    parameters: Parameters = []


class ValidateResult(BaseModel):
    valid: bool
    errors: list[SqlIssueOut]
    placeholders: list[str]
    """Parámetros usados en el SQL, por orden de aparición."""
    undeclared: list[str]
    unused: list[str]


class PreviewRequest(_ParametersMixin):
    connection_id: int
    sql: Annotated[str, SqlText]
    parameters: Parameters = []
    values: dict[str, Any] = Field(default_factory=dict)
    limit: Annotated[int, Field(ge=1, le=10_000)] | None = None
    query_id: int | None = Field(
        default=None,
        description="Consulta que se está editando (basta con tener permiso de edición en ella).",
    )


class ResultColumnOut(BaseModel):
    name: str
    type: ColumnType
    source_type: str


class PreviewResult(BaseModel):
    columns: list[ResultColumnOut]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    limit: int
    duration_ms: int


# --- Utilidades --------------------------------------------------------------------------------


def _connection(db: Session, connection_id: int) -> DbConnection:
    connection = db.get(DbConnection, connection_id)
    if connection is None:
        raise InvalidParameterError("La conexión no existe", code="connection_not_found")
    return connection


def _check(analysis: SqlAnalysis, parameters: list[ParameterDef]) -> None:
    if not analysis.valid:
        raise InvalidSqlError(
            analysis.errors[0].message,
            detail=[_issue(e).model_dump() for e in analysis.errors],
        )
    declared = {p.name for p in parameters}
    undeclared = [p for p in analysis.placeholders if p not in declared]
    if undeclared:
        raise InvalidSqlError(
            f"Parámetros sin declarar: {', '.join(undeclared)}",
            code="undeclared_parameters",
            detail=undeclared,
        )


def _issue(issue: SqlIssue) -> SqlIssueOut:
    return SqlIssueOut(message=issue.message, line=issue.line, column=issue.column)


def _ensure_name_free(db: Session, name: str, exclude: int | None = None) -> None:
    stmt = select(SavedQuery.id).where(func.lower(SavedQuery.name) == name.lower())
    if exclude is not None:
        stmt = stmt.where(SavedQuery.id != exclude)
    if db.scalar(stmt) is not None:
        raise ConflictError("Ya existe una consulta con ese nombre", code="name_taken")


def _check_sources(db: Session, principal: Principal, parameters: list[ParameterDef]) -> None:
    if message := check_sources(db, principal, parameters):
        raise InvalidParameterError(message)


def _summary_fields(query: SavedQuery, permissions: frozenset[ObjectPermission]) -> dict[str, Any]:
    owner = query.owner
    return {
        "id": query.id,
        "name": query.name,
        "description": query.description,
        "connection": ConnectionRef(
            id=query.connection.id,
            name=query.connection.name,
            engine=ServerEngine(query.connection.server.engine),
        ),
        "owner": OwnerRef(id=owner.id, username=owner.username, display_name=owner.display_name)
        if owner
        else None,
        "updated_at": query.updated_at,
        "permissions": sorted(permissions, key=list(ObjectPermission).index),
    }


def _retention(query: SavedQuery, settings: Settings) -> RetentionOut:
    default = settings.datasets.retention()
    policy = RetentionPolicy.from_json(query.retention) if query.retention else default
    return RetentionOut(
        custom=query.retention is not None,
        policy=RetentionIn.of(policy),
        default=RetentionIn.of(default),
    )


def _detail(
    db: Session, principal: Principal, query: SavedQuery, settings: Settings
) -> QueryDetail:
    permissions = object_permissions(db, principal, ObjectType.QUERY, query.id)
    return QueryDetail(
        **_summary_fields(query, permissions),
        sql=query.sql_text,
        parameters=load_parameters(db, query.parameters),
        columns=[ColumnMeta.model_validate(c) for c in query.columns],
        on_demand=query.on_demand,
        on_demand_interval=query.on_demand_interval,
        version=query.version,
        retention=_retention(query, settings),
        dataset_id=db.scalar(select(Dataset.id).where(Dataset.query_id == query.id)),
    )


def _apply_retention(db: Session, storage: Storage, query: SavedQuery, settings: Settings) -> None:
    """Aplica al momento la retención de la consulta a sus snapshots."""
    dataset = db.scalar(select(Dataset).where(Dataset.query_id == query.id))
    if dataset is None:
        return
    policy, tz = retention_for(db, query, settings.datasets, settings.worker.timezone)
    removed = prune(db, storage, dataset, policy, tz)
    if removed:
        log.info("retencion_aplicada", consulta=query.name, borrados=removed)


def _get(db: Session, query_id: int) -> SavedQuery:
    # require_object ya ha respondido 404 si no existe.
    return db.get_one(SavedQuery, query_id)


def _audit(  # noqa: PLR0917 (datos del evento)
    audit: AuditDep,
    action: AuditAction,
    actor: Principal,
    query: SavedQuery,
    detail: dict[str, Any] | None = None,
    result: AuditResult = AuditResult.SUCCESS,
) -> None:
    audit(
        action,
        actor.user,
        result=result,
        object_type=AuditObjectType.QUERY,
        object_id=query.id,
        object_name=query.name,
        detail=detail,
    )


# --- Endpoints ---------------------------------------------------------------------------------


@router.get("", response_model=list[QuerySummary], summary="Listar consultas")
def list_queries(db: SessionDep, principal: CurrentPrincipal) -> list[QuerySummary]:
    """Las consultas que el usuario puede ver."""
    stmt = select(SavedQuery).order_by(func.lower(SavedQuery.name))
    ids = accessible_object_ids(db, principal, ObjectType.QUERY, ObjectPermission.VIEW)
    if ids is not None:
        if not ids:
            return []
        stmt = stmt.where(SavedQuery.id.in_(ids))
    return [
        QuerySummary(
            **_summary_fields(q, object_permissions(db, principal, ObjectType.QUERY, q.id))
        )
        for q in db.scalars(stmt)
    ]


@router.post(
    "",
    response_model=QueryDetail,
    status_code=HTTPStatus.CREATED,
    summary="Crear una consulta",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def create_query(
    body: QueryCreate, db: SessionDep, settings: SettingsDep, actor: QueryCreator, audit: AuditDep
) -> QueryDetail:
    connection = _connection(db, body.connection_id)
    _check(analyze(body.sql, ServerEngine(connection.server.engine)), body.parameters)
    _check_sources(db, actor, body.parameters)
    _ensure_name_free(db, body.name)
    query = SavedQuery(
        name=body.name,
        description=body.description,
        connection=connection,
        sql_text=body.sql,
        parameters=[p.stored() for p in body.parameters],
        columns=[c.model_dump(mode="json", exclude_none=True) for c in body.columns],
        owner=actor.user,
        on_demand=body.on_demand,
        on_demand_interval=body.on_demand_interval,
    )
    db.add(query)
    db.flush()
    versions.record(db, query, actor.username)
    _audit(audit, AuditAction.QUERY_CREATE, actor, query, {"connection": connection.name})
    log.info("consulta_creada", consulta=query.name, por=actor.username)
    return _detail(db, actor, query, settings)


@router.post("/validate", response_model=ValidateResult, summary="Validar el SQL de una consulta")
def validate_query(body: ValidateRequest, db: SessionDep, _: CurrentPrincipal) -> ValidateResult:
    connection = _connection(db, body.connection_id)
    analysis = analyze(body.sql, ServerEngine(connection.server.engine))
    declared = [p.name for p in body.parameters]
    return ValidateResult(
        valid=analysis.valid,
        errors=[_issue(e) for e in analysis.errors],
        placeholders=analysis.placeholders,
        undeclared=[p for p in analysis.placeholders if p not in declared],
        unused=[p for p in declared if p not in analysis.placeholders],
    )


def _authorize_preview(db: Session, principal: Principal, body: PreviewRequest) -> None:
    if principal.has(Permission.QUERIES_CREATE):
        return
    if body.query_id is not None:
        granted = object_permissions(db, principal, ObjectType.QUERY, body.query_id)
        query = db.get(SavedQuery, body.query_id)
        # Quien solo edita una consulta previsualiza contra su conexión, no contra otras.
        if (
            ObjectPermission.EDIT in granted
            and query is not None
            and query.connection_id == body.connection_id
        ):
            return
    raise ForbiddenError("No tienes permiso para esta operación")


@router.post(
    "/preview",
    response_model=PreviewResult,
    summary="Vista previa contra la fuente",
    description="Ejecuta el SQL (válido y de solo lectura) leyendo como mucho `limit` filas y "
    "con el tiempo máximo de la vista previa. Los errores de la fuente responden 502.",
    responses={
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
    },
)
def preview_query(  # noqa: PLR0917 (petición, cuerpo y dependencias)
    request: Request,
    body: PreviewRequest,
    db: SessionDep,
    settings: SettingsDep,
    principal: CurrentPrincipal,
    audit: AuditDep,
) -> PreviewResult:
    _authorize_preview(db, principal, body)
    connection = _connection(db, body.connection_id)
    if not connection.is_active:
        raise ConnectionInactiveError
    engine = ServerEngine(connection.server.engine)
    _check(analyze(body.sql, engine), body.parameters)
    _check_sources(db, principal, body.parameters)
    cfg = settings.connections
    limit = min(body.limit or cfg.preview_rows, cfg.preview_max_rows)
    pool = pool_for(request.app.state.pools, request.app.state.secret_box, connection, cfg)
    query = db.get(SavedQuery, body.query_id) if body.query_id is not None else None
    event: dict[str, Any] = {
        "action": AuditAction.QUERY_PREVIEW,
        "object_type": AuditObjectType.QUERY if query else AuditObjectType.CONNECTION,
        "object_id": query.id if query else connection.id,
        "object_name": query.name if query else connection.name,
    }
    try:
        result = run_preview(
            pool,
            body.sql,
            load_parameters(db, body.parameters),
            body.values,
            limit,
            cfg.preview_timeout_seconds,
        )
    except ParameterBindingError as exc:
        raise InvalidParameterError(str(exc), detail={"parameter": exc.name}) from exc
    except AppError:
        raise
    except Exception as exc:
        error = SourceError(exc)
        audit(
            event.pop("action"),
            principal.user,
            result=AuditResult.FAILURE,
            detail={"error": error.message},
            **event,
        )
        db.commit()  # el evento se guarda aunque la petición falle
        log.warning("vista_previa_fallida", error=error.message, por=principal.username)
        raise error from exc
    audit(
        event.pop("action"),
        principal.user,
        detail={
            "rows": len(result.rows),
            "truncated": result.truncated,
            "duration_ms": result.duration_ms,
        },
        **event,
    )
    return PreviewResult(
        columns=[
            ResultColumnOut(name=c.name, type=c.type, source_type=c.source_type)
            for c in result.columns
        ],
        rows=result.rows,
        row_count=len(result.rows),
        truncated=result.truncated,
        limit=limit,
        duration_ms=result.duration_ms,
    )


@router.get(
    "/{query_id}",
    response_model=QueryDetail,
    summary="Obtener una consulta",
    responses={404: {"model": ErrorResponse}},
)
def get_query(
    query_id: int, db: SessionDep, settings: SettingsDep, principal: QueryViewer
) -> QueryDetail:
    return _detail(db, principal, _get(db, query_id), settings)


@router.patch(
    "/{query_id}",
    response_model=QueryDetail,
    summary="Modificar una consulta",
    responses={
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
def update_query(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    query_id: int,
    body: QueryUpdate,
    db: SessionDep,
    settings: SettingsDep,
    actor: QueryEditor,
    audit: AuditDep,
) -> QueryDetail:
    query = _get(db, query_id)
    before = versions.definition(query)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and body.name is None:
        raise InvalidParameterError("El nombre es obligatorio")
    connection = query.connection
    if body.connection_id is not None and body.connection_id != query.connection_id:
        if not actor.has(Permission.QUERIES_CREATE):
            raise ForbiddenError("Cambiar la conexión exige permiso para crear consultas")
        connection = _connection(db, body.connection_id)
    sql = body.sql if body.sql is not None else query.sql_text
    parameters = (
        body.parameters
        if body.parameters is not None
        else [ParameterDef.model_validate(p) for p in query.parameters]
    )
    _check(analyze(sql, ServerEngine(connection.server.engine)), parameters)
    if body.parameters is not None:
        _check_sources(db, actor, parameters)
    if body.name is not None:
        _ensure_name_free(db, body.name, exclude=query.id)
        query.name = body.name
    if "description" in changes:
        query.description = body.description
    query.connection = connection
    query.sql_text = sql
    query.parameters = [p.stored() for p in parameters]
    if body.columns is not None:
        query.columns = [c.model_dump(mode="json", exclude_none=True) for c in body.columns]
    if body.on_demand is not None:
        query.on_demand = body.on_demand
    if body.on_demand_interval is not None:
        query.on_demand_interval = body.on_demand_interval
    if "retention" in changes:
        query.retention = body.retention.policy().to_json() if body.retention else None
    db.flush()
    created = versions.bump(db, query, before, actor.username)
    if "retention" in changes:
        _apply_retention(db, request.app.state.storage, query, settings)
    detail: dict[str, Any] = {"changes": sorted(changes)}
    if created is not None:
        detail["version"] = created.version
    _audit(audit, AuditAction.QUERY_UPDATE, actor, query, detail)
    log.info(
        "consulta_modificada", consulta=query.name, cambios=sorted(changes), por=actor.username
    )
    return _detail(db, actor, query, settings)


@router.delete(
    "/{query_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar una consulta",
    description="Se borran también los permisos de los roles sobre ella y sus snapshots.",
    responses={404: {"model": ErrorResponse}},
)
def delete_query(
    request: Request, query_id: int, db: SessionDep, actor: QueryEditor, audit: AuditDep
) -> None:
    query = _get(db, query_id)
    ensure_not_combined(db, db.scalar(select(Dataset.id).where(Dataset.query_id == query.id)))
    _audit(audit, AuditAction.QUERY_DELETE, actor, query)
    delete_object_grants(db, ObjectType.QUERY, query.id)
    delete_files(db, request.app.state.storage, query)
    db.delete(query)
    log.info("consulta_borrada", consulta=query.name, por=actor.username)


# --- Versiones ---------------------------------------------------------------------------------


def _version_summaries(
    query: SavedQuery, items: list[SavedQueryVersion]
) -> list[QueryVersionSummary]:
    """Resúmenes de ``items`` (de la más reciente a la más antigua, todas las de la consulta)."""
    result = []
    for i, item in enumerate(items):
        older = items[i + 1] if i + 1 < len(items) else None
        changes = (
            versions.changed_fields(
                versions.version_definition(older), versions.version_definition(item)
            )
            if older
            else []
        )
        result.append(
            QueryVersionSummary(
                version=item.version,
                created_at=item.created_at,
                created_by=item.created_by,
                restored_from=item.restored_from,
                changes=changes,
                current=item.version == query.version,
            )
        )
    return result


@router.get(
    "/{query_id}/versions",
    response_model=list[QueryVersionSummary],
    summary="Versiones de una consulta",
    description="La más reciente primero. Cada cambio guardado en el nombre, la descripción, la "
    "conexión, el SQL, los parámetros o las columnas crea una versión.",
)
def list_query_versions(query_id: int, db: SessionDep, _: QueryViewer) -> list[QueryVersionSummary]:
    query = _get(db, query_id)
    return _version_summaries(query, versions.list_versions(db, query))


def _get_version(db: Session, query: SavedQuery, number: int) -> SavedQueryVersion:
    version = versions.get_version(db, query, number)
    if version is None:
        raise NotFoundError("La versión no existe")
    return version


@router.get(
    "/{query_id}/versions/{number}",
    response_model=QueryVersionDetail,
    summary="Obtener una versión de una consulta",
    responses={404: {"model": ErrorResponse}},
)
def get_query_version(
    query_id: int, number: int, db: SessionDep, _: QueryViewer
) -> QueryVersionDetail:
    query = _get(db, query_id)
    items = versions.list_versions(db, query)
    summaries = {s.version: s for s in _version_summaries(query, items)}
    version = _get_version(db, query, number)
    return QueryVersionDetail(
        **summaries[number].model_dump(),
        name=version.name,
        description=version.description,
        connection=VersionConnectionRef(
            id=version.connection_id,
            name=version.connection_name,
            exists=db.get(DbConnection, version.connection_id) is not None,
        ),
        sql=version.sql_text,
        parameters=version.parameters,
        columns=version.columns,
    )


@router.post(
    "/{query_id}/versions/{number}/restore",
    response_model=QueryDetail,
    summary="Restaurar una versión de una consulta",
    description="Crea una versión nueva con la definición de la indicada (el historial no se "
    "reescribe). El SQL y los parámetros se validan de nuevo.",
    responses={
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
def restore_query_version(  # noqa: PLR0917 (ruta y dependencias)
    query_id: int,
    number: int,
    db: SessionDep,
    settings: SettingsDep,
    actor: QueryEditor,
    audit: AuditDep,
) -> QueryDetail:
    query = _get(db, query_id)
    version = _get_version(db, query, number)
    connection = db.get(DbConnection, version.connection_id)
    if connection is None:
        raise ConnectionMissingError(
            f"La conexión «{version.connection_name}» de la versión {number} ya no existe"
        )
    if connection.id != query.connection_id and not actor.has(Permission.QUERIES_CREATE):
        raise ForbiddenError("Cambiar la conexión exige permiso para crear consultas")
    parameters = [ParameterDef.model_validate(p) for p in version.parameters]
    _check(analyze(version.sql_text, ServerEngine(connection.server.engine)), parameters)
    _check_sources(db, actor, parameters)
    _ensure_name_free(db, version.name, exclude=query.id)
    before = versions.definition(query)
    query.name = version.name
    query.description = version.description
    query.connection = connection
    query.sql_text = version.sql_text
    query.parameters = [p.stored() for p in parameters]
    query.columns = version.columns
    created = versions.bump(db, query, before, actor.username, restored_from=number)
    _audit(
        audit,
        AuditAction.QUERY_RESTORE,
        actor,
        query,
        {"restored": number, "version": created.version if created else query.version},
    )
    log.info("consulta_restaurada", consulta=query.name, version=number, por=actor.username)
    return _detail(db, actor, query, settings)
