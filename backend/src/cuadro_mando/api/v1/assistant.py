"""Asistentes con LLM: consultas, cuadros de mando y análisis de datos.

Las propuestas se devuelven para revisión: nunca se guardan ni se ejecutan solas. Qué datos
llegan al LLM lo decide la política ``CM_LLM__DATA_POLICY`` (``LlmLimits``); en cualquier caso,
con la seguridad del usuario y sin las columnas enmascaradas.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import AppError, ErrorResponse
from cuadro_mando.api.v1.connections import ConnectionsReader
from cuadro_mando.api.v1.dashboards import (
    ComponentDataOut,
    DashboardCreator,
    DashboardViewer,
    _visible_spec,
    component_data,
)
from cuadro_mando.api.v1.dashboards import _get as get_dashboard
from cuadro_mando.api.v1.datasets import NoSnapshotError, _columns, _current
from cuadro_mando.api.v1.datasets import _get as get_dataset
from cuadro_mando.api.v1.explorer import load_tables
from cuadro_mando.audit import AuditDep, AuditObjectType
from cuadro_mando.auth.authz import object_permissions
from cuadro_mando.auth.deps import CurrentPrincipal
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Permission, Principal
from cuadro_mando.config import LlmLimits, Settings
from cuadro_mando.connections import pool_for
from cuadro_mando.dashboards.spec import Component, ComponentType, DashboardSpec
from cuadro_mando.datasets.security import data_policy
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import Dataset, DbConnection, ServerEngine
from cuadro_mando.llm.analysis import (
    AnalysisContext,
    ColumnInfo,
    ComponentResult,
    analysis_messages,
    dashboard_context,
    dataset_context,
    example_values,
)
from cuadro_mando.llm.client import LlmDisabledError, LlmError, LlmUseCase
from cuadro_mando.llm.dashboard_assistant import (
    DatasetColumnInfo,
    DatasetInfo,
    check_reply,
    dashboard_messages,
    repair_messages,
)
from cuadro_mando.llm.service import LlmClientDep, ask
from cuadro_mando.llm.sql_assistant import (
    SchemaColumn,
    SchemaTable,
    check_proposal,
    describe_schema,
    examples_from_sample,
    parse_reply,
    sample_query,
    sql_messages,
)
from cuadro_mando.queries.params import ColumnType
from cuadro_mando.queries.service import preview

log = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/assistant",
    tags=["asistente"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
)

MAX_TABLES = 30
MAX_DATASETS = 10
EXAMPLE_SAMPLE_ROWS = 50
"""Filas que se leen de cada tabla para sacar los valores de ejemplo del asistente de SQL."""


class TableRef(BaseModel):
    schema_name: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)


class SqlAssistRequest(BaseModel):
    connection_id: int
    prompt: str = Field(min_length=3, max_length=4000, description="Qué debe obtener la consulta.")
    tables: list[TableRef] = Field(
        min_length=1, max_length=MAX_TABLES, description="Tablas que se dan como contexto."
    )
    current_sql: str | None = Field(
        default=None, max_length=100_000, description="SQL actual, para modificarlo."
    )
    parameters: list[str] = Field(
        default_factory=list, max_length=100, description="Parámetros ya declarados."
    )


class SqlIssueOut(BaseModel):
    message: str
    line: int | None
    column: int | None


class SqlAssistResult(BaseModel):
    sql: str
    explanation: str
    valid: bool
    errors: list[SqlIssueOut]
    placeholders: list[str]
    unknown_tables: list[str] = Field(description="Tablas que no estaban en el contexto.")
    context_truncated: bool
    example_tables: int = Field(
        default=0, description="Tablas de las que se enviaron valores de ejemplo."
    )
    model: str
    truncated: bool = Field(description="La respuesta del LLM se cortó por el límite de tokens.")


class DashboardAssistRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000, description="Qué debe mostrar el cuadro.")
    dataset_ids: list[int] = Field(
        min_length=1, max_length=MAX_DATASETS, description="Datasets que puede usar."
    )


class DashboardAssistResult(BaseModel):
    name: str
    description: str
    explanation: str
    spec: DashboardSpec
    issues: list[str] = Field(description="Problemas que quedan por revisar en el editor.")
    model: str
    attempts: int = Field(description="Peticiones al LLM (2 si hubo que corregir la primera).")
    example_datasets: int = Field(
        default=0, description="Datasets de los que se enviaron valores de ejemplo."
    )


class DatasetWithoutDataError(AppError):
    status_code = 422
    code = "dataset_without_data"


class UnknownTableError(AppError):
    status_code = 422
    code = "unknown_table"


def _context_tables(
    request: Request, db: SessionDep, settings: SettingsDep, body: SqlAssistRequest
) -> tuple[DbConnection, list[SchemaTable]]:
    connection: DbConnection | None = None
    by_schema: dict[str, dict[str, SchemaTable]] = {}
    for schema_name in dict.fromkeys(t.schema_name for t in body.tables):
        connection, listed = load_tables(request, db, settings, body.connection_id, schema_name)
        by_schema[schema_name] = {
            t.name.lower(): SchemaTable(
                schema=schema_name,
                name=t.name,
                kind=t.kind,
                comment=t.comment,
                columns=[SchemaColumn(c.name, c.type, c.nullable) for c in t.columns],
            )
            for t in listed.tables
        }
    tables = []
    for ref in dict.fromkeys((t.schema_name, t.name) for t in body.tables):
        table = by_schema[ref[0]].get(ref[1].lower())
        if table is None:
            raise UnknownTableError(
                f"La tabla «{ref[0]}.{ref[1]}» no existe", detail={"table": f"{ref[0]}.{ref[1]}"}
            )
        tables.append(table)
    assert connection is not None  # noqa: S101 (hay al menos una tabla)
    return connection, tables


def _with_examples(
    request: Request,
    settings: Settings,
    connection: DbConnection,
    tables: list[SchemaTable],
    limit: int,
) -> tuple[list[SchemaTable], int]:
    """Añade valores de ejemplo a las columnas leyendo una muestra acotada de cada tabla.

    Una tabla que no se puede leer se queda sin ejemplos: el asistente sigue con su estructura.
    """
    cfg = settings.connections
    pool = pool_for(request.app.state.pools, request.app.state.secret_box, connection, cfg)
    engine = ServerEngine(connection.server.engine)
    rows = min(EXAMPLE_SAMPLE_ROWS, cfg.preview_max_rows)
    result: list[SchemaTable] = []
    sampled = 0
    for table in tables:
        try:
            sample = preview(
                pool, sample_query(table, engine), [], {}, rows, cfg.preview_timeout_seconds
            )
        except Exception as exc:
            log.warning("ejemplos_sql_fallidos", tabla=table.qualified, error=str(exc))
            result.append(table)
            continue
        examples = examples_from_sample([c.name for c in sample.columns], sample.rows, limit)
        sampled += 1
        result.append(
            SchemaTable(
                schema=table.schema,
                name=table.name,
                kind=table.kind,
                comment=table.comment,
                columns=[
                    SchemaColumn(c.name, c.type, c.nullable, examples.get(c.name.lower(), ()))
                    for c in table.columns
                ],
            )
        )
    return result, sampled


@router.post(
    "/sql",
    response_model=SqlAssistResult,
    summary="Proponer una consulta SQL a partir de una petición",
    description=(
        "Envía al LLM la estructura de las tablas elegidas y la petición, y devuelve el SQL "
        "propuesto validado y una explicación. No se ejecuta ni se guarda. Con la política de "
        "datos `local`, y si el usuario puede crear consultas, se añaden unos pocos valores de "
        "ejemplo por columna leídos de una muestra de cada tabla."
    ),
)
def assist_sql(  # noqa: PLR0917 (cuerpo y dependencias)
    request: Request,
    body: SqlAssistRequest,
    db: SessionDep,
    settings: SettingsDep,
    client: LlmClientDep,
    audit: AuditDep,
    principal: ConnectionsReader,
) -> SqlAssistResult:
    if not client.available(LlmUseCase.SQL):
        raise LlmDisabledError("El asistente de consultas no está activado.")
    connection, tables = _context_tables(request, db, settings, body)
    engine = ServerEngine(connection.server.engine)
    limits = settings.llm.limits()
    example_tables = 0
    # Los ejemplos salen de la fuente: solo para quien ya podría previsualizar cualquier SQL.
    if limits.example_values > 0 and principal.has(Permission.QUERIES_CREATE):
        tables, example_tables = _with_examples(
            request, settings, connection, tables, limits.example_values
        )
    context = describe_schema(tables)
    reply = ask(
        client,
        audit,
        principal.user,
        sql_messages(
            engine,
            context,
            body.prompt,
            current_sql=body.current_sql,
            parameters=body.parameters,
        ),
        use_case=LlmUseCase.SQL,
        json_mode=True,
        object_type=AuditObjectType.CONNECTION,
        object_id=body.connection_id,
        detail={"tables": len(tables), "example_tables": example_tables},
    )
    sql, explanation = parse_reply(reply.content)
    proposal = check_proposal(sql, explanation, engine, tables)
    return SqlAssistResult(
        sql=proposal.sql,
        explanation=proposal.explanation,
        valid=proposal.valid,
        errors=[
            SqlIssueOut(message=e.message, line=e.line, column=e.column) for e in proposal.errors
        ],
        placeholders=proposal.placeholders,
        unknown_tables=proposal.unknown_tables,
        context_truncated=context.truncated,
        example_tables=example_tables,
        model=reply.model,
        truncated=reply.truncated,
    )


def _datasets(  # noqa: PLR0917 (petición, dependencias, datasets y límites)
    request: Request,
    db: SessionDep,
    settings: Settings,
    principal: DashboardCreator,
    ids: list[int],
    limits: LlmLimits,
) -> tuple[list[DatasetInfo], int]:
    """Datasets para el contexto y cuántos llevan valores de ejemplo (solo los que permiten el
    envío al LLM, con la seguridad del usuario y sin columnas enmascaradas)."""
    datasets = []
    with_examples = 0
    storage: Storage = request.app.state.storage
    for dataset_id in dict.fromkeys(ids):
        dataset, granted = get_dataset(db, principal, dataset_id, ObjectPermission.VIEW)
        snapshot = _current(db, dataset)
        columns = _columns(dataset, snapshot)
        if not columns:
            raise DatasetWithoutDataError(
                f"El dataset «{dataset.name}» todavía no tiene datos: ejecuta su consulta antes",
                detail={"dataset_id": dataset.id},
            )
        examples: dict[str, list[str]] = {}
        if (
            limits.example_values > 0
            and dataset.llm_allowed_with(limits.datasets_allowed_by_default)
            and snapshot is not None
            and snapshot.path is not None
        ):
            examples = example_values(
                storage.dataset(snapshot.path),
                [ColumnInfo(c.name, ColumnType(c.type), c.label) for c in columns],
                settings.datasets,
                data_policy(db, principal, dataset, granted),
                set(dataset.llm_masked_columns or []),
                limits.example_values,
            )
            with_examples += bool(examples)
        datasets.append(
            DatasetInfo(
                id=dataset.id,
                name=dataset.name,
                columns=[
                    DatasetColumnInfo(c.name, str(c.type), c.label, examples.get(c.name, []))
                    for c in columns
                ],
            )
        )
    return datasets, with_examples


@router.post(
    "/dashboard",
    response_model=DashboardAssistResult,
    summary="Proponer un cuadro de mando a partir de una descripción",
    description=(
        "Envía al LLM las columnas de los datasets elegidos y la descripción, y devuelve una "
        "especificación validada para abrirla en el editor. Si la primera propuesta no es "
        "válida, se pide una corrección. No crea el cuadro. Con la política de datos `local` "
        "se añaden los valores más frecuentes de las columnas de texto de los datasets que "
        "permiten el envío al LLM (con la seguridad del usuario y sin columnas enmascaradas)."
    ),
)
def assist_dashboard(  # noqa: PLR0917 (petición, cuerpo y dependencias)
    request: Request,
    body: DashboardAssistRequest,
    db: SessionDep,
    settings: SettingsDep,
    client: LlmClientDep,
    audit: AuditDep,
    principal: DashboardCreator,
) -> DashboardAssistResult:
    if not client.available(LlmUseCase.DASHBOARD):
        raise LlmDisabledError("El asistente de cuadros de mando no está activado.")
    datasets, example_datasets = _datasets(
        request, db, settings, principal, body.dataset_ids, settings.llm.limits()
    )
    messages = dashboard_messages(datasets, body.prompt)
    detail = {"datasets": len(datasets), "example_datasets": example_datasets}
    reply = ask(
        client,
        audit,
        principal.user,
        messages,
        use_case=LlmUseCase.DASHBOARD,
        json_mode=True,
        detail={**detail, "attempt": 1},
    )
    proposal = check_reply(reply.content, datasets)
    attempts = 1
    if not proposal.valid:
        reply = ask(
            client,
            audit,
            principal.user,
            repair_messages(messages, reply.content, proposal.issues),
            use_case=LlmUseCase.DASHBOARD,
            json_mode=True,
            detail={**detail, "attempt": 2},
        )
        retried = check_reply(reply.content, datasets)
        attempts = 2
        # Se queda con la corrección si es válida o al menos tiene una especificación.
        if retried.spec is not None or proposal.spec is None:
            proposal = retried
    if proposal.spec is None:
        raise LlmError(
            "El LLM no ha propuesto un cuadro de mando válido.",
            detail={"issues": proposal.issues},
        )
    return DashboardAssistResult(
        name=proposal.name or "Cuadro propuesto",
        description=proposal.description,
        explanation=proposal.explanation,
        spec=proposal.spec,
        issues=proposal.issues,
        model=reply.model,
        attempts=attempts,
        example_datasets=example_datasets,
    )


# --- Análisis de datos ---------------------------------------------------------------------


class LlmNotAllowedError(AppError):
    status_code = 403
    code = "llm_not_allowed"


class AnalysisRequest(BaseModel):
    question: str | None = Field(
        default=None, max_length=2000, description="Pregunta concreta (si no, análisis general)."
    )


class DashboardAnalysisRequest(AnalysisRequest):
    values: dict[str, Any] = Field(
        default={}, description="Valores de los filtros globales (si faltan, el inicial)."
    )


class AnalysisSent(BaseModel):
    """Qué se ha enviado al LLM."""

    rows: int | None
    columns: list[str]
    masked: list[str]
    sample_rows: int
    notes: list[str]
    skipped: list[str] = []


class AnalysisResult(BaseModel):
    analysis: str = Field(description="Análisis en Markdown.")
    model: str
    truncated: bool
    sent: AnalysisSent


def _analyze(  # noqa: PLR0917 (contexto, objeto y dependencias)
    client: LlmClientDep,
    audit: AuditDep,
    principal: Principal,
    context: AnalysisContext,
    question: str | None,
    object_type: AuditObjectType,
    object_id: int,
    object_name: str,
    skipped: list[str] | None = None,
) -> AnalysisResult:
    reply = ask(
        client,
        audit,
        principal.user,
        analysis_messages(context, question),
        use_case=LlmUseCase.ANALYSIS,
        object_type=object_type,
        object_id=object_id,
        object_name=object_name,
        detail={**context.summary(), "question": bool(question and question.strip())},
    )
    return AnalysisResult(
        analysis=reply.content.strip(),
        model=reply.model,
        truncated=reply.truncated,
        sent=AnalysisSent(
            rows=context.rows,
            columns=context.columns,
            masked=context.masked,
            sample_rows=context.sample_rows,
            notes=context.notes,
            skipped=skipped or [],
        ),
    )


def _require_analysis(client: LlmClientDep) -> None:
    if not client.available(LlmUseCase.ANALYSIS):
        raise LlmDisabledError("El análisis con LLM no está activado.")


@router.post(
    "/analysis/datasets/{dataset_id}",
    response_model=AnalysisResult,
    summary="Analizar un dataset con el LLM",
    description=(
        "Solo si el dataset lo permite (o no lo ha decidido y la política de datos es `local`). "
        "Se envían agregados (recuento, estadísticas y valores "
        "frecuentes) y una muestra acotada si la seguridad no exige agregación; siempre con la "
        "seguridad del usuario y sin las columnas enmascaradas."
    ),
)
def analyze_dataset(  # noqa: PLR0917 (ruta, cuerpo y dependencias)
    request: Request,
    dataset_id: int,
    body: AnalysisRequest,
    db: SessionDep,
    settings: SettingsDep,
    client: LlmClientDep,
    audit: AuditDep,
    principal: CurrentPrincipal,
) -> AnalysisResult:
    _require_analysis(client)
    dataset, granted = get_dataset(db, principal, dataset_id, ObjectPermission.VIEW)
    limits = settings.llm.limits()
    if not dataset.llm_allowed_with(limits.datasets_allowed_by_default):
        raise LlmNotAllowedError("Los datos de este dataset no se pueden enviar al LLM.")
    snapshot = _current(db, dataset)
    if snapshot is None or snapshot.path is None:
        raise NoSnapshotError
    storage: Storage = request.app.state.storage
    context = dataset_context(
        dataset.name,
        [ColumnInfo(c.name, ColumnType(c.type), c.label) for c in _columns(dataset, snapshot)],
        storage.dataset(snapshot.path),
        settings.datasets,
        data_policy(db, principal, dataset, granted),
        set(dataset.llm_masked_columns or []),
        sample_rows=limits.sample_rows,
        max_chars=limits.context_chars,
    )
    return _analyze(
        client,
        audit,
        principal,
        context,
        body.question,
        AuditObjectType.DATASET,
        dataset.id,
        dataset.name,
    )


def _component_result(
    component: Component, data: ComponentDataOut, masked: set[str]
) -> ComponentResult:
    """Quita las columnas enmascaradas: dimensiones, columnas y medidas sobre ellas."""
    assert component.data is not None  # noqa: S101
    measures = {f"m{i}": m.column for i, m in enumerate(component.data.measures)}
    keep, headers, dropped = [], [], []
    for index, column in enumerate(data.columns):
        source = measures.get(column.name, column.name)
        if source is not None and source in masked:
            dropped.append(source)
            continue
        keep.append(index)
        headers.append(column.label or column.name)
    return ComponentResult(
        title=component.title or component.id,
        type=str(component.type),
        headers=headers,
        rows=[[row[i] for i in keep] for row in data.rows],
        dropped=dropped,
    )


@router.post(
    "/analysis/dashboards/{dashboard_id}",
    response_model=AnalysisResult,
    summary="Analizar un cuadro de mando con el LLM",
    description=(
        "Envía los datos de los componentes (ya agregados, con los filtros indicados y la "
        "seguridad del usuario) cuyos datasets permiten el envío al LLM, sin columnas "
        "enmascaradas. Los demás se omiten."
    ),
)
def analyze_dashboard(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    dashboard_id: int,
    body: DashboardAnalysisRequest,
    db: SessionDep,
    settings: SettingsDep,
    client: LlmClientDep,
    audit: AuditDep,
    principal: DashboardViewer,
    draft: Annotated[bool, Query()] = False,
) -> AnalysisResult:
    _require_analysis(client)
    dashboard = get_dashboard(db, dashboard_id)
    permissions = object_permissions(db, principal, ObjectType.DASHBOARD, dashboard.id)
    raw, _ = _visible_spec(dashboard, permissions, draft)
    spec = DashboardSpec.model_validate(raw)
    limits = settings.llm.limits()
    results: list[ComponentResult] = []
    skipped: list[str] = []
    texts = [
        c.text.strip()[:2000] for c in spec.components if c.type == ComponentType.TEXT and c.text
    ]
    for component in spec.components:
        if component.data is None:
            continue
        title = component.title or component.id
        dataset = db.get(Dataset, component.data.dataset_id)
        if dataset is None or not dataset.llm_allowed_with(limits.datasets_allowed_by_default):
            skipped.append(title)
            continue
        try:
            data = component_data(
                request, db, settings, principal, component, spec.filters, body.values
            )
        except AppError:
            skipped.append(title)
            continue
        results.append(_component_result(component, data, set(dataset.llm_masked_columns or [])))
    if not results:
        raise LlmNotAllowedError(
            "Ningún componente de este cuadro tiene datos que se puedan enviar al LLM."
        )
    filters = [
        f"{f.label}: {json.dumps(body.values[f.id], ensure_ascii=False, default=str)}"
        for f in spec.filters
        if body.values.get(f.id) not in (None, [], {})
    ]
    context = dashboard_context(
        dashboard.name,
        filters,
        results,
        skipped,
        texts,
        max_rows=limits.component_rows,
        max_chars=limits.context_chars,
    )
    return _analyze(
        client,
        audit,
        principal,
        context,
        body.question,
        AuditObjectType.DASHBOARD,
        dashboard.id,
        dashboard.name,
        skipped,
    )
