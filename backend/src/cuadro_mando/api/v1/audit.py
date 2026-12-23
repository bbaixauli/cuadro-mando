"""Consulta de la auditoría (permiso ``audit.view``)."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterator
from typing import Annotated, Any, Literal

import pyarrow as pa
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, sessionmaker

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import ErrorResponse
from cuadro_mando.api.v1.schemas import Page
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType, AuditResult
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.datasets.export import ExportColumn, ExportFormat, ExportStats
from cuadro_mando.datasets.exporting import file_name, iter_bytes
from cuadro_mando.datasets.system import USAGE_KEY, audit_dataset, refresh_audit_dataset
from cuadro_mando.db.models import AuditEvent, Dashboard, DatasetSnapshot
from cuadro_mando.queries.params import ColumnType

router = APIRouter(
    prefix="/audit",
    tags=["auditoría"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)

AuditReader = Annotated[Principal, require(Permission.AUDIT_VIEW)]


class AuditEventOut(BaseModel):
    id: int
    occurred_at: dt.datetime
    user_id: int | None
    username: str | None
    action: str
    result: str
    object_type: str | None
    object_id: str | None
    object_name: str | None
    client_ip: str | None
    user_agent: str | None
    request_id: str | None
    duration_ms: int | None
    detail: dict[str, Any] | None

    model_config = {"from_attributes": True}


class AuditCatalog(BaseModel):
    actions: list[AuditAction]
    results: list[AuditResult]
    object_types: list[AuditObjectType]


@router.get("/catalog", response_model=AuditCatalog, summary="Acciones y resultados auditados")
def catalog(_: AuditReader) -> AuditCatalog:
    return AuditCatalog(
        actions=list(AuditAction),
        results=list(AuditResult),
        object_types=list(AuditObjectType),
    )


class AuditFilters:
    """Filtros de la búsqueda (y la exportación) de eventos."""

    def __init__(  # noqa: PLR0917 (un parámetro por filtro de la URL)
        self,
        username: Annotated[
            str | None, Query(max_length=100, description="Usuario (contiene, sin mayúsculas)")
        ] = None,
        action: Annotated[list[AuditAction] | None, Query()] = None,
        result: Annotated[AuditResult | None, Query()] = None,
        object_type: Annotated[AuditObjectType | None, Query()] = None,
        object_id: Annotated[str | None, Query(max_length=64)] = None,
        since: Annotated[AwareDatetime | None, Query(description="Desde (incluida)")] = None,
        until: Annotated[AwareDatetime | None, Query(description="Hasta (excluida)")] = None,
    ) -> None:
        self.username = username
        self.action = action
        self.result = result
        self.object_type = object_type
        self.object_id = object_id
        self.since = since
        self.until = until

    def statement(self) -> Select[AuditEvent]:
        stmt = select(AuditEvent)
        if self.username and self.username.strip():
            pattern = f"%{self.username.strip().lower()}%"
            stmt = stmt.where(func.lower(AuditEvent.username).like(pattern))
        if self.action:
            stmt = stmt.where(AuditEvent.action.in_([a.value for a in self.action]))
        if self.result:
            stmt = stmt.where(AuditEvent.result == self.result.value)
        if self.object_type:
            stmt = stmt.where(AuditEvent.object_type == self.object_type.value)
        if self.object_id:
            stmt = stmt.where(AuditEvent.object_id == self.object_id)
        if self.since:
            stmt = stmt.where(AuditEvent.occurred_at >= self.since)
        if self.until:
            stmt = stmt.where(AuditEvent.occurred_at < self.until)
        return stmt.order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())

    def describe(self) -> dict[str, Any]:
        """Filtros usados, para dejarlos en la auditoría de la exportación."""
        values = {
            "username": self.username,
            "action": [a.value for a in self.action] if self.action else None,
            "result": self.result,
            "object_type": self.object_type,
            "object_id": self.object_id,
            "since": self.since.isoformat() if self.since else None,
            "until": self.until.isoformat() if self.until else None,
        }
        return {k: v for k, v in values.items() if v}


Filters = Annotated[AuditFilters, Depends()]


@router.get("/events", response_model=Page[AuditEventOut], summary="Buscar eventos de auditoría")
def list_events(
    db: SessionDep,
    _: AuditReader,
    filters: Filters,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> Page[AuditEventOut]:
    stmt = filters.statement()
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    events = db.scalars(stmt.offset(offset).limit(limit)).all()
    return Page(
        items=[AuditEventOut.model_validate(e) for e in events],
        total=total,
        offset=offset,
        limit=limit,
    )


EXPORT_COLUMNS = [
    ExportColumn("occurred_at", ColumnType.DATETIME, "Fecha"),
    ExportColumn("username", ColumnType.STRING, "Usuario"),
    ExportColumn("action", ColumnType.STRING, "Acción"),
    ExportColumn("result", ColumnType.STRING, "Resultado"),
    ExportColumn("object_type", ColumnType.STRING, "Tipo de objeto"),
    ExportColumn("object_id", ColumnType.STRING, "Id del objeto"),
    ExportColumn("object_name", ColumnType.STRING, "Objeto"),
    ExportColumn("duration_ms", ColumnType.INTEGER, "Duración (ms)"),
    ExportColumn("client_ip", ColumnType.STRING, "IP"),
    ExportColumn("user_agent", ColumnType.STRING, "Navegador"),
    ExportColumn("request_id", ColumnType.STRING, "Petición"),
    ExportColumn("detail", ColumnType.STRING, "Detalle"),
]
_BATCH = 2000


def _batches(
    factory: sessionmaker[Session], stmt: Select[AuditEvent], limit: int
) -> Iterator[pa.RecordBatch]:
    """Lotes de eventos leídos con su propia sesión (la respuesta se envía al terminar la de la
    petición)."""
    names = [c.name for c in EXPORT_COLUMNS]
    with factory() as db:
        rows: list[list[Any]] = []
        for event in db.scalars(stmt.limit(limit).execution_options(yield_per=_BATCH)):
            rows.append(
                [
                    json.dumps(event.detail, ensure_ascii=False)
                    if name == "detail" and event.detail
                    else getattr(event, name)
                    for name in names
                ]
            )
            if len(rows) >= _BATCH:
                yield _batch(names, rows)
                rows = []
        if rows:
            yield _batch(names, rows)


def _batch(names: list[str], rows: list[list[Any]]) -> pa.RecordBatch:
    return pa.record_batch([pa.array(list(col)) for col in zip(*rows, strict=True)], names=names)


@router.get(
    "/events/export",
    summary="Exportar eventos de auditoría",
    description="Los eventos que cumplen los filtros (los más recientes primero) en CSV, Excel o "
    "JSON, hasta `CM_AUDIT__EXPORT_MAX_ROWS`. Cabeceras `X-Row-Count` y `X-Truncated`.",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/csv": {}, "application/json": {}, ExportFormat.XLSX.media_type: {}},
            "description": "El fichero.",
        }
    },
)
def export_events(  # noqa: PLR0917 (petición, filtros y dependencias)
    request: Request,
    db: SessionDep,
    settings: SettingsDep,
    principal: AuditReader,
    audit: AuditDep,
    filters: Filters,
    format: Annotated[ExportFormat, Query()] = ExportFormat.CSV,  # noqa: A002
    csv_delimiter: Annotated[Literal[",", ";", "\t"], Query()] = ",",
) -> StreamingResponse:
    stmt = filters.statement()
    limit = settings.audit.export_max_rows
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = min(total, limit)
    audit(
        AuditAction.AUDIT_EXPORT,
        principal.user,
        detail={"format": format.value, "rows": rows, "filters": filters.describe()},
    )
    db.commit()
    name = file_name("auditoria", format)
    content = iter_bytes(
        format,
        EXPORT_COLUMNS,
        _batches(request.app.state.session_factory, stmt, limit),
        ExportStats(),
        csv_delimiter=csv_delimiter,
    )
    return StreamingResponse(
        content,
        media_type=format.media_type,
        headers={
            "Content-Disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{name}",
            "X-Row-Count": str(rows),
            "X-Truncated": "true" if total > limit else "false",
        },
    )


class UsageOut(BaseModel):
    dashboard_id: int | None
    """Cuadro de uso de la aplicación (``None`` si se ha retirado)."""
    dataset_id: int | None
    refreshed_at: dt.datetime | None
    """Última generación del dataset de auditoría."""
    events: int | None


def _usage(db: Session) -> UsageOut:
    dataset = audit_dataset(db)
    snapshot = (
        db.get(DatasetSnapshot, dataset.current_snapshot_id)
        if dataset is not None and dataset.current_snapshot_id
        else None
    )
    return UsageOut(
        dashboard_id=db.scalar(select(Dashboard.id).where(Dashboard.system_key == USAGE_KEY)),
        dataset_id=dataset.id if dataset else None,
        refreshed_at=snapshot.finished_at if snapshot else None,
        events=snapshot.row_count if snapshot else None,
    )


@router.get("/usage", response_model=UsageOut, summary="Cuadro de uso de la aplicación")
def usage(db: SessionDep, _: AuditReader) -> UsageOut:
    return _usage(db)


@router.post(
    "/usage/refresh",
    response_model=UsageOut,
    summary="Regenerar el dataset de uso",
    description="Vuelve a generar el dataset de auditoría con los eventos de los últimos "
    "`CM_AUDIT__DATASET_DAYS` días (lo hace también el planificador según "
    "`CM_AUDIT__DATASET_CRON`).",
)
def refresh_usage(
    request: Request, db: SessionDep, settings: SettingsDep, principal: AuditReader
) -> UsageOut:
    refresh_audit_dataset(
        db,
        request.app.state.storage,
        settings.audit.dataset_days,
        settings.worker.timezone,
        actor=principal.username,
    )
    return _usage(db)
