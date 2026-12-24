"""Descargas de datasets en CSV, Excel y JSON (permiso ``download``).

Se exporta el resultado de una consulta sobre el último snapshot, o sobre uno anterior de los que
se conservan con ``snapshot_id`` (los mismos filtros, agrupación y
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
    DataReader,
    Resolved,
    SnapshotParam,
    _get,
    query_error,
    resolve,
)
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.deps import CurrentPrincipal
from cuadro_mando.auth.permissions import ObjectPermission, Principal
from cuadro_mando.config import Settings
from cuadro_mando.datasets.export import ExportFormat, ExportStats
from cuadro_mando.datasets.exporting import export_columns, file_name, iter_bytes, purge_expired
from cuadro_mando.datasets.query import (
    DatasetQuery,
    DatasetQueryError,
    count,
    open_stream,
)
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.datasets.url_query import url_query
from cuadro_mando.db.models import Dataset, DatasetExport, SnapshotStatus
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
    snapshot_id: SnapshotParam = None,
) -> Any:
    dataset, granted = _get(db, principal, dataset_id, ObjectPermission.DOWNLOAD)
    cfg = settings.datasets
    storage: Storage = request.app.state.storage
    resolved = resolve(
        db,
        storage,
        principal,
        dataset,
        granted,
        snapshot_id=snapshot_id,
        wanted=ObjectPermission.DOWNLOAD,
    )
    spec = DatasetQuery.model_validate(body.model_dump(exclude={"format", "csv_delimiter"}))
    source = resolved.source
    policy = resolved.policy
    try:
        rows = min(count(source, spec, cfg, policy), cfg.export_max_rows)
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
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
            policy=_stored_policy(resolved),
            snapshot_id=resolved.snapshot.id if resolved.snapshot else None,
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

    return _stream_file(
        dataset=dataset,
        resolved=resolved,
        spec=spec,
        fmt=body.format,
        csv_delimiter=body.csv_delimiter,
        rows=rows,
        max_rows=cfg.export_max_rows,
        settings=settings,
        principal=principal,
        audit=audit,
        request=request,
    )


def _stored_policy(resolved: Resolved) -> dict[str, Any]:
    """Política que guarda una exportación asíncrona; en un combinado, también el cruce."""
    data = resolved.policy.to_json()
    if resolved.combined is not None:
        data["combined"] = resolved.combined.to_json() | {"meta": _meta(resolved)}
    return data


def _meta(resolved: Resolved) -> dict[str, dict[str, Any]]:
    return {c.name: {"label": c.label, "format": c.format} for c in resolved.columns}


def _stream_file(
    *,
    dataset: Dataset,
    resolved: Resolved,
    spec: DatasetQuery,
    fmt: ExportFormat,
    csv_delimiter: str,
    rows: int,
    max_rows: int,
    settings: Settings,
    principal: Principal,
    audit: AuditDep,
    request: Request,
    offset: int = 0,
) -> StreamingResponse:
    """Descarga en *streaming* (auditada) de ``spec`` sobre el snapshot."""
    try:
        stream = open_stream(
            resolved.source,
            spec,
            settings.datasets,
            max_rows=max_rows,
            policy=resolved.policy,
            offset=offset,
        )
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
    combined = resolved.combined is not None
    columns = export_columns(dataset, stream.schema, _meta(resolved) if combined else None)
    detail: dict[str, Any] = {"format": fmt.value, "rows": rows}
    if resolved.snapshot is not None:
        detail["snapshot"] = resolved.snapshot.id
    else:
        detail["datasets"] = [c.dataset_id for c in resolved.combined.components]  # type: ignore[union-attr]
    token = getattr(request.state, "api_token", None)
    if token is not None:
        detail["token"] = token.prefix
    audit(
        AuditAction.DATASET_DOWNLOAD,
        principal.user,
        object_type=AuditObjectType.DATASET,
        object_id=dataset.id,
        object_name=dataset.name,
        detail=detail,
    )
    log.info("descarga", dataset=dataset.name, formato=fmt.value, filas=rows)
    content = iter_bytes(fmt, columns, stream.batches(), ExportStats(), csv_delimiter=csv_delimiter)
    return StreamingResponse(
        content,
        media_type=fmt.media_type,
        headers={
            "Content-Disposition": _disposition(file_name(dataset.name, fmt)),
            "X-Row-Count": str(rows),
            "X-Truncated": str(rows >= max_rows).lower(),
            "Cache-Control": "no-store",
        },
    )


# --- API de descarga (tokens) ---------------------------------------------------------------------

CSV_DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t", ",": ",", ";": ";"}
FILE_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "text/csv": {"example": "provincia,total\r\nAlicante,1250.5\r\nValencia,980\r\n"},
            "application/json": {
                "example": [{"provincia": "Alicante", "total": 1250.5}],
            },
            ExportFormat.XLSX.media_type: {},
        },
        "description": "El fichero, con las cabeceras `X-Row-Count` y `X-Truncated`.",
    },
    409: {"model": ErrorResponse, "description": "El dataset aún no tiene datos."},
    422: {"model": ErrorResponse, "description": "Consulta no válida."},
}


def _download(  # noqa: PLR0917 (petición, consulta y dependencias)
    request: Request,
    dataset_id: int,
    spec: DatasetQuery,
    fmt: ExportFormat,
    csv_delimiter: str,
    db: Session,
    settings: Settings,
    principal: Principal,
    audit: AuditDep,
    snapshot_id: int | None = None,
) -> StreamingResponse:
    dataset, granted = _get(db, principal, dataset_id, ObjectPermission.DOWNLOAD)
    cfg = settings.datasets
    storage: Storage = request.app.state.storage
    resolved = resolve(
        db,
        storage,
        principal,
        dataset,
        granted,
        snapshot_id=snapshot_id,
        wanted=ObjectPermission.DOWNLOAD,
    )
    max_rows = min(spec.limit, cfg.export_max_rows)
    try:
        total = count(resolved.source, spec, cfg, resolved.policy)
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
    return _stream_file(
        dataset=dataset,
        resolved=resolved,
        spec=spec,
        fmt=fmt,
        csv_delimiter=csv_delimiter,
        rows=max(0, min(total - spec.offset, max_rows)),
        max_rows=max_rows,
        settings=settings,
        principal=principal,
        audit=audit,
        request=request,
        offset=spec.offset,
    )


@router.get(
    "/datasets/{dataset_id}/data",
    summary="Descargar los datos de un dataset (API)",
    description="Para integraciones: acepta tokens de API con ámbito `read` (`Authorization: "
    "Bearer cm_…`) y la sesión web. Exige permiso `download` sobre el dataset y aplica la "
    "seguridad de datos del usuario del token. Responde siempre en *streaming*, hasta "
    "`CM_DATASETS__EXPORT_MAX_ROWS` filas (y como mucho `limit`).\n\n"
    "Ejemplos:\n\n"
    "- `?format=json&columns=provincia,importe&filter=importe:ge:100&sort=-importe`\n"
    "- `?filter=provincia:in:Valencia|Alicante&filter=fecha:between:2026-01-01|2026-01-31`\n"
    "- `?group_by=provincia&aggregate=sum:importe:total&aggregate=count::filas&format=xlsx`\n\n"
    "Operadores de `filter`: `eq`, `ne`, `lt`, `le`, `gt`, `ge`, `in`, `not_in`, `between`, "
    "`contains`, `starts_with`, `is_null`, `not_null`. En `in`, `not_in` y `between` los "
    "valores se separan con `|`. Para consultas más complejas, `POST` con la misma ruta.",
    response_class=StreamingResponse,
    responses=FILE_RESPONSES,
)
def get_dataset_data(  # noqa: PLR0917 (un parámetro por opción de la URL)
    request: Request,
    dataset_id: int,
    db: SessionDep,
    settings: SettingsDep,
    principal: DataReader,
    audit: AuditDep,
    fmt: Annotated[ExportFormat, Query(alias="format")] = ExportFormat.CSV,
    columns: Annotated[
        str | None,
        Query(description="Columnas separadas por comas.", examples=["provincia,importe"]),
    ] = None,
    filters: Annotated[
        list[str],
        Query(
            alias="filter",
            description="`columna:operador:valor`, repetible.",
            examples=["importe:ge:100"],
        ),
    ] = [],  # noqa: B006 (FastAPI no comparte el valor por defecto entre peticiones)
    group_by: Annotated[
        str | None, Query(description="Columnas por las que agrupar, separadas por comas.")
    ] = None,
    aggregates: Annotated[
        list[str],
        Query(
            alias="aggregate",
            description="`funcion[:columna[:alias]]`, repetible: `count`, `count_distinct`, "
            "`sum`, `avg`, `min`, `max`.",
            examples=["sum:importe:total"],
        ),
    ] = [],  # noqa: B006
    sort: Annotated[
        str | None,
        Query(
            description="Columnas separadas por comas; `-` delante, descendente.",
            examples=["-importe,provincia"],
        ),
    ] = None,
    limit: Annotated[int | None, Query(ge=1)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    csv_delimiter: Annotated[
        Literal["comma", "semicolon", "tab"], Query(description="Separador del CSV.")
    ] = "comma",
    snapshot_id: SnapshotParam = None,
) -> StreamingResponse:
    try:
        spec = url_query(
            columns,
            filters,
            group_by,
            aggregates,
            sort,
            limit or settings.datasets.export_max_rows,
            offset,
        )
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
    return _download(
        request,
        dataset_id,
        spec,
        fmt,
        CSV_DELIMITERS[csv_delimiter],
        db,
        settings,
        principal,
        audit,
        snapshot_id,
    )


class DataRequest(DatasetQuery):
    format: ExportFormat = ExportFormat.CSV
    csv_delimiter: Literal[",", ";", "\t"] = ","
    limit: Annotated[int, Field(ge=1)] | None = Field(  # type: ignore[assignment]
        default=None, description="Por defecto, `CM_DATASETS__EXPORT_MAX_ROWS`."
    )


@router.post(
    "/datasets/{dataset_id}/data",
    summary="Descargar los datos de un dataset con una consulta en JSON (API)",
    description="Como `GET`, con la consulta en el cuerpo (filtros, agrupación, agregaciones, "
    "orden y paginación con la misma estructura que `/datasets/{id}/query`).",
    response_class=StreamingResponse,
    responses=FILE_RESPONSES,
)
def post_dataset_data(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    dataset_id: int,
    body: DataRequest,
    db: SessionDep,
    settings: SettingsDep,
    principal: DataReader,
    audit: AuditDep,
    snapshot_id: SnapshotParam = None,
) -> StreamingResponse:
    spec = DatasetQuery.model_validate(
        body.model_dump(exclude={"format", "csv_delimiter"})
        | {"limit": body.limit or settings.datasets.export_max_rows}
    )
    return _download(
        request,
        dataset_id,
        spec,
        body.format,
        body.csv_delimiter,
        db,
        settings,
        principal,
        audit,
        snapshot_id,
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
