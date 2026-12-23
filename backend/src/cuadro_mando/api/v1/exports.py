"""Descargas de datasets en CSV, Excel y JSON (permiso ``download``).

Se exporta el resultado de una consulta sobre el último snapshot (los mismos filtros, agrupación y
orden que ``POST /datasets/{id}/query``, sin paginar). Si caben en
``CM_DATASETS__EXPORT_SYNC_MAX_ROWS`` filas, el fichero se envía al momento en *streaming*; si no,
lo prepara un worker (202) y el usuario lo descarga desde ``/exports`` cuando está listo.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from http import HTTPStatus
from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import ConflictError, ErrorResponse, NotFoundError
from cuadro_mando.api.v1.datasets import (
    InvalidDatasetQueryError,
    NoSnapshotError,
    _current,
    _get,
)
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.deps import CurrentPrincipal
from cuadro_mando.auth.permissions import ObjectPermission, Principal
from cuadro_mando.datasets.export import ExportFormat, ExportStats
from cuadro_mando.datasets.exporting import export_columns, file_name, iter_bytes, purge_expired
from cuadro_mando.datasets.query import DatasetQuery, DatasetQueryError, count, open_stream
from cuadro_mando.datasets.security import row_policy
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import DatasetExport, SnapshotStatus
from cuadro_mando.db.types import utcnow
from cuadro_mando.jobs.tasks import Jobs

log = structlog.get_logger(__name__)
router = APIRouter(
    tags=["descargas"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)

READ_CHUNK = 1024 * 1024


class ExportRequest(DatasetQuery):
    format: ExportFormat
    csv_delimiter: Literal[",", ";", "\t"] = Field(
        default=",", description="Separador del CSV (Excel en español suele esperar «;»)."
    )


class ExportOut(BaseModel):
    id: int
    dataset_id: int
    dataset_name: str
    format: ExportFormat
    status: SnapshotStatus
    file_name: str
    row_count: int | None
    size_bytes: int | None
    truncated: bool
    error: str | None
    created_at: dt.datetime
    finished_at: dt.datetime | None
    expires_at: dt.datetime

    @classmethod
    def of(cls, e: DatasetExport) -> ExportOut:
        return cls(
            id=e.id,
            dataset_id=e.dataset_id,
            dataset_name=e.dataset.name,
            format=ExportFormat(e.export_format),
            status=SnapshotStatus(e.status),
            file_name=e.file_name,
            row_count=e.row_count,
            size_bytes=e.size_bytes,
            truncated=e.truncated,
            error=e.error,
            created_at=e.created_at,
            finished_at=e.finished_at,
            expires_at=e.expires_at,
        )


def _disposition(name: str) -> str:
    return f"attachment; filename=\"{name}\"; filename*=UTF-8''{name}"


@router.post(
    "/datasets/{dataset_id}/export",
    summary="Descargar un dataset",
    description="Responde con el fichero (200, en *streaming*) o, si es grande, con la "
    "exportación en cola (202, `ExportOut`) que preparará un worker. Cabeceras del fichero: "
    "`X-Row-Count` y `X-Truncated` (si se cortó en `CM_DATASETS__EXPORT_MAX_ROWS`).",
    status_code=HTTPStatus.OK,
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {
                "text/csv": {},
                "application/json": {},
                ExportFormat.XLSX.media_type: {},
            },
            "description": "El fichero.",
        },
        202: {"model": ExportOut, "description": "Exportación en cola."},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
def export_dataset(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    dataset_id: int,
    body: ExportRequest,
    db: SessionDep,
    settings: SettingsDep,
    principal: CurrentPrincipal,
    audit: AuditDep,
) -> Any:
    dataset, granted = _get(db, principal, dataset_id, ObjectPermission.DOWNLOAD)
    snapshot = _current(db, dataset)
    if snapshot is None or snapshot.path is None:
        raise NoSnapshotError
    cfg = settings.datasets
    storage: Storage = request.app.state.storage
    spec = DatasetQuery.model_validate(body.model_dump(exclude={"format", "csv_delimiter"}))
    source = storage.dataset(snapshot.path)
    policy = row_policy(db, principal, dataset, granted)
    try:
        rows = min(count(source, spec, cfg, policy), cfg.export_max_rows)
    except DatasetQueryError as exc:
        raise InvalidDatasetQueryError(str(exc)) from exc
    name = file_name(dataset.name, body.format)
    event: dict[str, Any] = {
        "object_type": AuditObjectType.DATASET,
        "object_id": dataset.id,
        "object_name": dataset.name,
    }

    if rows > cfg.export_sync_max_rows:
        purge_expired(db, storage)
        export = DatasetExport(
            dataset=dataset,
            user_id=principal.user.id,
            export_format=body.format.value,
            status=SnapshotStatus.QUEUED,
            spec=spec.model_dump(mode="json"),
            policy=policy.to_json(),
            snapshot_id=snapshot.id,
            file_name=name,
            truncated=False,
            expires_at=utcnow() + dt.timedelta(hours=cfg.export_ttl_hours),
        )
        db.add(export)
        db.flush()
        audit(
            AuditAction.DATASET_EXPORT,
            principal.user,
            detail={"format": body.format.value, "rows": rows, "export": export.id},
            **event,
        )
        db.commit()  # el worker debe verla al recibir el mensaje
        jobs: Jobs = request.app.state.jobs
        jobs.enqueue_export(export.id)
        log.info("exportacion_en_cola", dataset=dataset.name, filas=rows, por=principal.username)
        return JSONResponse(
            ExportOut.of(export).model_dump(mode="json"), status_code=HTTPStatus.ACCEPTED
        )

    try:
        stream = open_stream(source, spec, cfg, max_rows=cfg.export_max_rows, policy=policy)
    except DatasetQueryError as exc:
        raise InvalidDatasetQueryError(str(exc)) from exc
    columns = export_columns(dataset, stream.schema)
    audit(
        AuditAction.DATASET_DOWNLOAD,
        principal.user,
        detail={"format": body.format.value, "rows": rows, "snapshot": snapshot.id},
        **event,
    )
    log.info("descarga", dataset=dataset.name, formato=body.format.value, filas=rows)
    content = iter_bytes(
        body.format, columns, stream.batches(), ExportStats(), csv_delimiter=body.csv_delimiter
    )
    return StreamingResponse(
        content,
        media_type=body.format.media_type,
        headers={
            "Content-Disposition": _disposition(name),
            "X-Row-Count": str(rows),
            "X-Truncated": str(rows >= cfg.export_max_rows).lower(),
            "Cache-Control": "no-store",
        },
    )


# --- Exportaciones asíncronas ---------------------------------------------------------------------


def _mine(db: Session, principal: Principal, export_id: int) -> DatasetExport:
    export = db.get(DatasetExport, export_id)
    if export is None or export.user_id != principal.user.id:
        raise NotFoundError("La exportación no existe")
    return export


@router.get(
    "/exports",
    response_model=list[ExportOut],
    summary="Mis exportaciones",
    description="Las del usuario actual, las más recientes primero. Las caducadas se borran.",
)
def list_exports(
    request: Request,
    db: SessionDep,
    principal: CurrentPrincipal,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[ExportOut]:
    purge_expired(db, request.app.state.storage)
    exports = db.scalars(
        select(DatasetExport)
        .where(DatasetExport.user_id == principal.user.id)
        .order_by(DatasetExport.created_at.desc(), DatasetExport.id.desc())
        .limit(limit)
    )
    return [ExportOut.of(e) for e in exports]


@router.get(
    "/exports/{export_id}",
    response_model=ExportOut,
    summary="Una exportación",
    responses={404: {"model": ErrorResponse}},
)
def get_export(export_id: int, db: SessionDep, principal: CurrentPrincipal) -> ExportOut:
    return ExportOut.of(_mine(db, principal, export_id))


@router.get(
    "/exports/{export_id}/file",
    summary="Descargar una exportación",
    response_class=StreamingResponse,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def download_export(
    request: Request,
    export_id: int,
    db: SessionDep,
    principal: CurrentPrincipal,
    audit: AuditDep,
) -> StreamingResponse:
    export = _mine(db, principal, export_id)
    # Se vuelve a comprobar el permiso: puede haberse retirado desde que se pidió.
    _get(db, principal, export.dataset_id, ObjectPermission.DOWNLOAD)
    if export.status != SnapshotStatus.SUCCESS or export.path is None:
        raise ConflictError("La exportación no está lista", code="export_not_ready")
    storage: Storage = request.app.state.storage
    source = storage.open_input(export.path)
    audit(
        AuditAction.DATASET_DOWNLOAD,
        principal.user,
        object_type=AuditObjectType.DATASET,
        object_id=export.dataset_id,
        object_name=export.dataset.name,
        detail={"format": export.export_format, "rows": export.row_count, "export": export.id},
    )

    def chunks() -> Iterator[bytes]:
        try:
            while chunk := source.read(READ_CHUNK):
                yield chunk
        finally:
            source.close()

    fmt = ExportFormat(export.export_format)
    return StreamingResponse(
        chunks(),
        media_type=fmt.media_type,
        headers={
            "Content-Disposition": _disposition(export.file_name),
            "Content-Length": str(export.size_bytes or 0),
            "X-Row-Count": str(export.row_count or 0),
            "Cache-Control": "no-store",
        },
    )


@router.delete(
    "/exports/{export_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar una exportación",
    responses={404: {"model": ErrorResponse}},
)
def delete_export(
    request: Request, export_id: int, db: SessionDep, principal: CurrentPrincipal
) -> None:
    export = _mine(db, principal, export_id)
    if export.path:
        request.app.state.storage.delete(export.path)
    db.delete(export)
