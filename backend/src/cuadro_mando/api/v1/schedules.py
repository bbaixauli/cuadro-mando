"""Planificación de consultas y ejecución manual (permiso ``edit`` sobre la consulta).

La ejecución planificada es el modo por defecto: el planificador lanza la consulta según su cron
con los valores guardados y los workers la materializan en un snapshot. La ejecución manual crea
un snapshot «en cola» que un worker procesa; el progreso se sigue en el historial del dataset.
"""

from __future__ import annotations

import datetime as dt
import zoneinfo
from http import HTTPStatus
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import (
    AppError,
    ConflictError,
    ErrorResponse,
    ForbiddenError,
    NotFoundError,
    RateLimitedError,
)
from cuadro_mando.api.v1.datasets import SnapshotOut
from cuadro_mando.api.v1.queries import (
    InvalidParameterError,
    QueryEditor,
    QueryExecutor,
    QueryViewer,
)
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType, AuditResult
from cuadro_mando.auth.authz import object_permissions
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Principal
from cuadro_mando.datasets.retention import RetentionReason
from cuadro_mando.datasets.snapshots import dataset_for_query, dataset_retention, queue_snapshot
from cuadro_mando.db.models import (
    Dataset,
    DatasetSnapshot,
    QuerySchedule,
    SavedQuery,
    ServerEngine,
    SnapshotStatus,
)
from cuadro_mando.db.types import utcnow
from cuadro_mando.jobs.scheduler import cron_trigger, next_run
from cuadro_mando.jobs.tasks import Jobs
from cuadro_mando.queries.params import ParameterBindingError, resolve_values
from cuadro_mando.queries.service import json_value
from cuadro_mando.tables.choices import load_parameters

log = structlog.get_logger(__name__)
router = APIRouter(
    prefix="/queries/{query_id}",
    tags=["planificación"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)

ACTIVE_RUN_GRACE = dt.timedelta(hours=1)
"""Margen sobre el tiempo máximo de la consulta tras el que una ejecución colgada no bloquea."""


class InvalidScheduleError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_schedule"


class ScheduleIn(BaseModel):
    cron: Annotated[str, Field(min_length=9, max_length=100)] = Field(
        description="Cinco campos: minuto hora día mes día-de-la-semana (p. ej. «0 6 * * 1-5»)."
    )
    timezone: Annotated[str, Field(max_length=64)] | None = Field(
        default=None, description="Zona horaria IANA; por defecto, la de la instalación."
    )
    values: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    max_retries: Annotated[int, Field(ge=0, le=20)] | None = None

    @field_validator("cron")
    @classmethod
    def _strip(cls, value: str) -> str:
        return " ".join(value.split())


class ScheduleOut(BaseModel):
    cron: str
    timezone: str
    values: dict[str, Any]
    enabled: bool
    max_retries: int
    next_run_at: dt.datetime | None
    last_enqueued_at: dt.datetime | None
    updated_at: dt.datetime

    @classmethod
    def of(cls, s: QuerySchedule) -> ScheduleOut:
        return cls(
            cron=s.cron,
            timezone=s.timezone,
            values=s.param_values,
            enabled=s.enabled,
            max_retries=s.max_retries,
            next_run_at=next_run(s.cron, s.timezone) if s.enabled else None,
            last_enqueued_at=s.last_enqueued_at,
            updated_at=s.updated_at,
        )


class RunRequest(BaseModel):
    values: dict[str, Any] | None = Field(
        default=None, description="Valores de los parámetros; por defecto, los de la planificación."
    )


def _schedule(db: Session, query_id: int) -> QuerySchedule | None:
    return db.scalar(select(QuerySchedule).where(QuerySchedule.query_id == query_id))


def _check_values(db: Session, query: SavedQuery, values: dict[str, Any]) -> dict[str, Any]:
    """Valores ya resueltos (con los de por defecto), en JSON; 422 si alguno no es válido."""
    parameters = load_parameters(db, query.parameters)
    try:
        resolved = resolve_values(parameters, values, ServerEngine(query.connection.server.engine))
    except ParameterBindingError as exc:
        raise InvalidParameterError(str(exc), detail={"parameter": exc.name}) from exc
    return {k: json_value(v) for k, v in resolved.items()}


@router.get(
    "/schedule",
    response_model=ScheduleOut | None,
    summary="Planificación de una consulta",
    description="`null` si la consulta no está planificada.",
)
def get_schedule(query_id: int, db: SessionDep, _: QueryViewer) -> ScheduleOut | None:
    schedule = _schedule(db, query_id)
    return ScheduleOut.of(schedule) if schedule else None


@router.put(
    "/schedule",
    response_model=ScheduleOut,
    summary="Planificar una consulta",
    responses={422: {"model": ErrorResponse}},
)
def put_schedule(  # noqa: PLR0917 (ruta, cuerpo y dependencias)
    query_id: int,
    body: ScheduleIn,
    db: SessionDep,
    settings: SettingsDep,
    actor: QueryEditor,
    audit: AuditDep,
) -> ScheduleOut:
    query = db.get_one(SavedQuery, query_id)
    timezone = body.timezone or settings.worker.timezone
    try:
        zoneinfo.ZoneInfo(timezone)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError) as exc:
        raise InvalidScheduleError(f"Zona horaria desconocida: {timezone}") from exc
    try:
        cron_trigger(body.cron, timezone)
    except ValueError as exc:
        raise InvalidScheduleError(f"Expresión cron no válida: {exc}") from exc
    _check_values(db, query, body.values)
    schedule = _schedule(db, query_id) or QuerySchedule(query_id=query_id)
    schedule.cron = body.cron
    schedule.timezone = timezone
    schedule.param_values = body.values
    schedule.enabled = body.enabled
    schedule.max_retries = (
        body.max_retries if body.max_retries is not None else settings.worker.max_retries
    )
    db.add(schedule)
    db.flush()
    db.refresh(schedule)
    audit(
        AuditAction.QUERY_SCHEDULE,
        actor.user,
        object_type=AuditObjectType.QUERY,
        object_id=query.id,
        object_name=query.name,
        detail={"cron": schedule.cron, "timezone": timezone, "enabled": schedule.enabled},
    )
    log.info("planificacion", consulta=query.name, cron=schedule.cron, por=actor.username)
    return ScheduleOut.of(schedule)


@router.delete("/schedule", status_code=HTTPStatus.NO_CONTENT, summary="Quitar la planificación")
def delete_schedule(query_id: int, db: SessionDep, actor: QueryEditor, audit: AuditDep) -> None:
    schedule = _schedule(db, query_id)
    if schedule is None:
        return
    query = db.get_one(SavedQuery, query_id)
    db.delete(schedule)
    audit(
        AuditAction.QUERY_SCHEDULE,
        actor.user,
        object_type=AuditObjectType.QUERY,
        object_id=query.id,
        object_name=query.name,
        detail={"deleted": True},
    )


def active_run(db: Session, query: SavedQuery, timeout_seconds: int) -> DatasetSnapshot | None:
    """Ejecución en cola o en curso de la consulta (las colgadas hace mucho no cuentan)."""
    dataset = dataset_for_query(db, query)
    limit = utcnow() - dt.timedelta(seconds=timeout_seconds) - ACTIVE_RUN_GRACE
    return db.scalar(
        select(DatasetSnapshot)
        .where(
            DatasetSnapshot.dataset_id == dataset.id,
            DatasetSnapshot.status.in_([SnapshotStatus.QUEUED, SnapshotStatus.RUNNING]),
            DatasetSnapshot.started_at >= limit,
        )
        .limit(1)
    )


def on_demand_key(query_id: int) -> str:
    return f"cm:bajo-demanda:{query_id}"


class RunOut(SnapshotOut):
    progress_rows: int | None = Field(
        default=None, description="Filas escritas hasta ahora (solo en ejecuciones en curso)."
    )


def _runs_out(
    jobs: Jobs,
    snapshots: list[DatasetSnapshot],
    reasons: dict[int, set[RetentionReason]] | None = None,
) -> list[RunOut]:
    running = [s.id for s in snapshots if s.status == SnapshotStatus.RUNNING]
    progress = jobs.progress(running)
    return [
        RunOut(**SnapshotOut.of(s, reasons).model_dump(), progress_rows=progress.get(s.id))
        for s in snapshots
    ]


def _can_edit(db: Session, actor: Principal, query_id: int) -> bool:
    return ObjectPermission.EDIT in object_permissions(db, actor, ObjectType.QUERY, query_id)


@router.post(
    "/run",
    response_model=RunOut,
    status_code=HTTPStatus.ACCEPTED,
    summary="Ejecutar ahora",
    description="Encola la ejecución para los workers; el progreso se ve en `GET …/runs`.\n\n"
    "- Con permiso de **edición**, siempre (origen `manual`).\n"
    "- Con permiso de **ejecución**, solo si la consulta admite ejecución bajo demanda "
    "(403 `on_demand_disabled`) y no se ha lanzado otra en los últimos `on_demand_interval` "
    "segundos (429 `rate_limited`, con `Retry-After`). Origen `on_demand`.\n\n"
    "409 `already_running` si ya hay una en cola o en curso.",
    responses={
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
def run_now(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    query_id: int,
    db: SessionDep,
    settings: SettingsDep,
    actor: QueryExecutor,
    audit: AuditDep,
    body: RunRequest | None = None,
) -> RunOut:
    query = db.get_one(SavedQuery, query_id)
    editor = _can_edit(db, actor, query_id)
    if not editor and not query.on_demand:
        raise ForbiddenError(
            "La consulta no admite ejecución bajo demanda", code="on_demand_disabled"
        )
    connection = query.connection
    if not connection.is_active:
        raise ConflictError("La conexión está desactivada", code="connection_inactive")
    timeout = connection.query_timeout_seconds or settings.connections.query_timeout_seconds
    if active_run(db, query, timeout) is not None:
        raise ConflictError("La consulta ya se está ejecutando", code="already_running")
    schedule = _schedule(db, query_id)
    values = body.values if body and body.values is not None else None
    resolved = _check_values(
        db, query, values if values is not None else (schedule.param_values if schedule else {})
    )
    jobs: Jobs = request.app.state.jobs
    trigger = "manual" if editor else "on_demand"
    event: dict[str, Any] = {
        "object_type": AuditObjectType.QUERY,
        "object_id": query.id,
        "object_name": query.name,
    }
    # Rate limit atómico entre réplicas: la clave caduca al acabar el intervalo.
    if (
        not editor
        and query.on_demand_interval > 0
        and not jobs.redis.set(
            on_demand_key(query.id), actor.username, nx=True, ex=query.on_demand_interval
        )
    ):
        retry_after = max(int(jobs.redis.ttl(on_demand_key(query.id))), 1)
        audit(
            AuditAction.QUERY_RUN,
            actor.user,
            result=AuditResult.FAILURE,
            detail={"mode": trigger, "error": "rate_limited", "retry_after": retry_after},
            **event,
        )
        db.commit()  # el intento queda auditado aunque se rechace
        raise RateLimitedError(
            f"Se ha ejecutado hace poco: espera {retry_after} s", retry_after=retry_after
        )
    snapshot = queue_snapshot(db, query, trigger, actor.username)
    snapshot.parameters = resolved  # visibles en el historial mientras está en cola
    audit(
        AuditAction.QUERY_RUN,
        actor.user,
        detail={"snapshot": snapshot.id, "mode": trigger, "values": values},
        **event,
    )
    db.commit()  # el worker debe ver el snapshot al recibir el mensaje
    jobs.enqueue(
        query.id,
        snapshot.id,
        max_retries=schedule.max_retries if schedule else settings.worker.max_retries,
        values=values,
    )
    log.info(
        "ejecucion", modo=trigger, consulta=query.name, snapshot=snapshot.id, por=actor.username
    )
    return RunOut(**SnapshotOut.of(snapshot).model_dump())


@router.get(
    "/runs",
    response_model=list[RunOut],
    summary="Historial de ejecuciones",
    description="Snapshots del dataset de la consulta, los más recientes primero (también los "
    "fallidos, cancelados, en cola y en curso, estos con su progreso).",
)
def list_runs(
    request: Request,
    query_id: int,
    db: SessionDep,
    settings: SettingsDep,
    _: QueryViewer,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
) -> list[RunOut]:
    snapshots = db.scalars(
        select(DatasetSnapshot)
        .join(Dataset, Dataset.id == DatasetSnapshot.dataset_id)
        .where(Dataset.query_id == query_id)
        .order_by(DatasetSnapshot.started_at.desc(), DatasetSnapshot.id.desc())
        .limit(limit)
    )
    dataset = db.scalar(select(Dataset).where(Dataset.query_id == query_id))
    reasons = (
        dataset_retention(db, dataset, settings.datasets, settings.worker.timezone)
        if dataset
        else {}
    )
    return _runs_out(request.app.state.jobs, list(snapshots), reasons)


@router.post(
    "/runs/{snapshot_id}/cancel",
    response_model=RunOut,
    status_code=HTTPStatus.ACCEPTED,
    summary="Cancelar una ejecución",
    description="Una en cola se cancela al momento; una en curso, cuando el worker escribe el "
    "siguiente lote (o al agotar su tiempo máximo si la fuente aún no ha devuelto filas). "
    "También se descartan sus reintentos pendientes. Puede cancelarla quien edita la consulta o "
    "quien la lanzó. 409 `not_active` si ya ha terminado.",
    responses={409: {"model": ErrorResponse}},
)
def cancel_run(  # noqa: PLR0917 (petición, ruta y dependencias)
    request: Request,
    query_id: int,
    snapshot_id: int,
    db: SessionDep,
    actor: QueryExecutor,
    audit: AuditDep,
) -> RunOut:
    query = db.get_one(SavedQuery, query_id)
    snapshot = db.get(DatasetSnapshot, snapshot_id)
    dataset = db.get(Dataset, snapshot.dataset_id) if snapshot else None
    if snapshot is None or dataset is None or dataset.query_id != query.id:
        raise NotFoundError("La ejecución no existe")
    if snapshot.triggered_by != actor.username and not _can_edit(db, actor, query_id):
        raise ForbiddenError("Solo puede cancelarla quien la lanzó o quien edita la consulta")
    if snapshot.status not in {SnapshotStatus.QUEUED, SnapshotStatus.RUNNING}:
        raise ConflictError("La ejecución ya ha terminado", code="not_active")
    jobs: Jobs = request.app.state.jobs
    jobs.request_cancel(query.id, actor.username)
    if snapshot.status == SnapshotStatus.QUEUED:
        snapshot.status = SnapshotStatus.CANCELLED
        snapshot.error = f"Cancelada por {actor.username}"
        snapshot.finished_at = utcnow()
    audit(
        AuditAction.QUERY_CANCEL,
        actor.user,
        object_type=AuditObjectType.QUERY,
        object_id=query.id,
        object_name=query.name,
        detail={"snapshot": snapshot.id},
    )
    db.flush()
    log.info("cancelacion", consulta=query.name, snapshot=snapshot.id, por=actor.username)
    return _runs_out(jobs, [snapshot])[0]
