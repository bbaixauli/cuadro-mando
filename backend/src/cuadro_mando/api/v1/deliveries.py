"""Envíos de los resultados de una consulta planificada (#100).

Verlos pide poder editar la consulta; crearlos, cambiarlos o borrarlos, además, el permiso
«Programar envíos» (``deliveries.manage``): sacar datos de la aplicación es distinto de editar una
consulta. Solo se envían los resultados de las ejecuciones **planificadas**.
"""

from __future__ import annotations

import datetime as dt
from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import AppError, ConflictError, ErrorResponse, NotFoundError
from cuadro_mando.api.v1.queries import QueryEditor
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.config import MailSettings
from cuadro_mando.datasets.export import ExportFormat
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import (
    DatasetSnapshot,
    DeliveryKind,
    DeliveryRun,
    DeliveryStatus,
    DeliveryTarget,
    QueryDelivery,
    QuerySchedule,
    SavedQuery,
    SnapshotStatus,
)
from cuadro_mando.db.types import utcnow
from cuadro_mando.deliveries import links
from cuadro_mando.deliveries.mail import check_addresses
from cuadro_mando.deliveries.options import EmailOptions, FileOptions
from cuadro_mando.deliveries.service import SUPPORTED_KINDS, options_model
from cuadro_mando.deliveries.templates import Mode, TemplateError, check, check_folder
from cuadro_mando.jobs.tasks import Jobs

router = APIRouter(
    prefix="/queries/{query_id}/deliveries",
    tags=["envíos"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)

DeliveryManager = Annotated[Principal, require(Permission.DELIVERIES_MANAGE)]


class InvalidDeliveryError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_delivery"


class DeliveryIn(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    kind: DeliveryKind = Field(description="De momento, «email» o «smb» (carpeta de red).")
    target_id: int | None = Field(
        default=None, description="Destino (Administración → Conexiones); vacío en el correo."
    )
    export_format: ExportFormat
    file_name: Annotated[str | None, Field(max_length=300)] = Field(
        default=None,
        description="Plantilla del nombre del fichero, sin extensión: {consulta}, {fecha}, "
        "{fecha:%Y%m%d}, {filas} y {param.<nombre>}. Vacía, el de las descargas.",
    )
    options: dict[str, Any] = Field(
        default_factory=dict,
        description="En el correo: to, cc, bcc, subject y body (plantillas); en las carpetas: "
        "folder (subcarpeta, plantilla); en todos: csv_delimiter, zip y failure_emails.",
    )
    enabled: bool = True
    skip_empty: bool = Field(
        default=False, description="No entregar si el resultado no tiene filas."
    )


class LinkOut(BaseModel):
    expires_at: dt.datetime | None
    downloads: int
    active: bool = Field(description="Si se puede descargar (no ha caducado ni se ha revocado).")


class DeliveryRunOut(BaseModel):
    id: int
    delivery_id: int
    delivery_name: str
    kind: str
    snapshot_id: int
    status: DeliveryStatus
    attempt: int
    created_at: dt.datetime
    started_at: dt.datetime | None
    finished_at: dt.datetime | None
    file_name: str | None
    row_count: int | None
    size_bytes: int | None
    truncated: bool
    error: str | None
    detail: dict[str, Any] | None
    triggered_by: str | None
    link: LinkOut | None

    @classmethod
    def of(cls, run: DeliveryRun) -> DeliveryRunOut:
        link = None
        if run.link_hash is not None:
            link = LinkOut(
                expires_at=run.link_expires_at,
                downloads=run.link_downloads,
                active=links.is_live(run),
            )
        return cls(
            id=run.id,
            delivery_id=run.delivery_id,
            delivery_name=run.delivery.name,
            kind=run.delivery.kind,
            snapshot_id=run.snapshot_id,
            status=DeliveryStatus(run.status),
            attempt=run.attempt,
            created_at=run.created_at,
            started_at=run.started_at,
            finished_at=run.finished_at,
            file_name=run.file_name,
            row_count=run.row_count,
            size_bytes=run.size_bytes,
            truncated=run.truncated,
            error=run.error,
            detail=run.detail,
            triggered_by=run.triggered_by,
            link=link,
        )


class TargetRef(BaseModel):
    id: int
    name: str
    kind: DeliveryKind
    address: str
    is_active: bool


class DeliveryOut(BaseModel):
    id: int
    query_id: int
    name: str
    kind: DeliveryKind
    target: TargetRef | None
    export_format: ExportFormat
    file_name: str | None
    options: dict[str, Any]
    enabled: bool
    skip_empty: bool
    created_by: str | None
    created_at: dt.datetime
    updated_at: dt.datetime
    last_run: DeliveryRunOut | None


class MailInfo(BaseModel):
    """Lo que el formulario necesita saber del servidor de correo (sin secretos)."""

    enabled: bool
    allowed_domains: list[str]
    max_attachment_mb: int
    public_url: bool = Field(description="Si hay URL pública para los enlaces de descarga.")
    link_days: int


class DeliveriesOut(BaseModel):
    items: list[DeliveryOut]
    can_manage: bool = Field(description="Si el usuario tiene «Programar envíos».")
    scheduled: bool = Field(description="Si la consulta tiene una planificación activa.")
    parameters: list[str] = Field(description="Parámetros de la consulta, para las plantillas.")
    mail: MailInfo


def _query(db: Session, query_id: int) -> SavedQuery:
    query = db.get(SavedQuery, query_id)
    if query is None:
        raise NotFoundError("La consulta no existe")
    return query


def _delivery(db: Session, query_id: int, delivery_id: int) -> QueryDelivery:
    delivery = db.get(QueryDelivery, delivery_id)
    if delivery is None or delivery.query_id != query_id:
        raise NotFoundError("El envío no existe")
    return delivery


def _parameters(query: SavedQuery) -> list[str]:
    return [str(p["name"]) for p in query.parameters or [] if p.get("name")]


def _last_runs(db: Session, delivery_ids: list[int]) -> dict[int, DeliveryRun]:
    if not delivery_ids:
        return {}
    latest = (
        select(func.max(DeliveryRun.id))
        .where(DeliveryRun.delivery_id.in_(delivery_ids))
        .group_by(DeliveryRun.delivery_id)
    )
    return {
        r.delivery_id: r for r in db.scalars(select(DeliveryRun).where(DeliveryRun.id.in_(latest)))
    }


def _out(delivery: QueryDelivery, last: DeliveryRun | None) -> DeliveryOut:
    t = delivery.target
    return DeliveryOut(
        id=delivery.id,
        query_id=delivery.query_id,
        name=delivery.name,
        kind=DeliveryKind(delivery.kind),
        target=TargetRef(
            id=t.id,
            name=t.name,
            kind=DeliveryKind(t.kind),
            address=t.address,
            is_active=t.is_active,
        )
        if t
        else None,
        export_format=ExportFormat(delivery.export_format),
        file_name=delivery.file_name,
        options=delivery.options or {},
        enabled=delivery.enabled,
        skip_empty=delivery.skip_empty,
        created_by=delivery.created_by,
        created_at=delivery.created_at,
        updated_at=delivery.updated_at,
        last_run=DeliveryRunOut.of(last) if last else None,
    )


def _target_for(db: Session, body: DeliveryIn) -> DeliveryTarget | None:
    if body.kind not in SUPPORTED_KINDS:
        raise InvalidDeliveryError(f"El tipo de envío «{body.kind}» no está disponible")
    if body.kind == DeliveryKind.EMAIL:
        return None
    if body.target_id is None:
        raise InvalidDeliveryError("Elige el destino del envío")
    target = db.get(DeliveryTarget, body.target_id)
    if target is None:
        raise InvalidDeliveryError("El destino no existe")
    if target.kind != body.kind:
        raise InvalidDeliveryError(f"El destino «{target.name}» no es de tipo «{body.kind}»")
    return target


def _validated(body: DeliveryIn, query: SavedQuery, mail: MailSettings) -> dict[str, Any]:
    """Opciones normalizadas; ``InvalidDeliveryError`` con los problemas si no valen."""
    try:
        options = options_model(body.kind).model_validate(body.options)
    except ValidationError as exc:
        problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
        raise InvalidDeliveryError("Opciones del envío no válidas", detail=problems) from exc
    recipients = options.recipients if isinstance(options, EmailOptions) else []
    problems = check_addresses(mail, [*recipients, *options.failure_emails])
    params = _parameters(query)
    templates: list[tuple[str, str | None, Mode]] = [
        ("Nombre del fichero", body.file_name, Mode.FILE)
    ]
    if isinstance(options, EmailOptions):
        templates += [("Asunto", options.subject, Mode.SUBJECT), ("Texto", options.body, Mode.TEXT)]
    for label, template, mode in templates:
        if not template:
            continue
        try:
            check(template, params, mode)
        except TemplateError as exc:
            problems.append(f"{label}: {exc}")
    if isinstance(options, FileOptions) and options.folder:
        try:
            check_folder(options.folder, params)
        except TemplateError as exc:
            problems.append(f"Subcarpeta: {exc}")
    if problems:
        raise InvalidDeliveryError("Revisa el envío", detail=problems)
    return options.model_dump()


def _config(delivery: QueryDelivery) -> dict[str, Any]:
    return {
        "name": delivery.name,
        "kind": delivery.kind,
        "target_id": delivery.target_id,
        "export_format": delivery.export_format,
        "file_name": delivery.file_name,
        "options": delivery.options,
        "enabled": delivery.enabled,
        "skip_empty": delivery.skip_empty,
    }


@router.get(
    "",
    response_model=DeliveriesOut,
    summary="Envíos de la consulta",
    description="Con la última entrega de cada uno y lo que el formulario necesita del correo.",
)
def list_deliveries(
    query_id: int, db: SessionDep, settings: SettingsDep, principal: QueryEditor
) -> DeliveriesOut:
    query = _query(db, query_id)
    deliveries = list(
        db.scalars(
            select(QueryDelivery)
            .where(QueryDelivery.query_id == query_id)
            .order_by(QueryDelivery.name, QueryDelivery.id)
        )
    )
    last = _last_runs(db, [d.id for d in deliveries])
    schedule = db.scalars(select(QuerySchedule).where(QuerySchedule.query_id == query_id)).first()
    mail = settings.mail
    return DeliveriesOut(
        items=[_out(d, last.get(d.id)) for d in deliveries],
        can_manage=principal.has(Permission.DELIVERIES_MANAGE),
        scheduled=bool(schedule and schedule.enabled),
        parameters=_parameters(query),
        mail=MailInfo(
            enabled=mail.enabled,
            allowed_domains=mail.allowed_domains,
            max_attachment_mb=mail.max_attachment_mb,
            public_url=bool(mail.public_url),
            link_days=mail.link_days,
        ),
    )


@router.post(
    "",
    response_model=DeliveryOut,
    status_code=HTTPStatus.CREATED,
    summary="Crear un envío",
    responses={422: {"model": ErrorResponse}},
)
def create_delivery(  # noqa: PLR0917 (ruta, cuerpo y dependencias)
    query_id: int,
    body: DeliveryIn,
    db: SessionDep,
    settings: SettingsDep,
    audit: AuditDep,
    actor: QueryEditor,
    _: DeliveryManager,
) -> DeliveryOut:
    query = _query(db, query_id)
    delivery = QueryDelivery(
        query_id=query.id,
        name=body.name.strip(),
        kind=body.kind,
        target=_target_for(db, body),
        export_format=body.export_format,
        file_name=(body.file_name or "").strip() or None,
        options=_validated(body, query, settings.mail),
        enabled=body.enabled,
        skip_empty=body.skip_empty,
        created_by=actor.username,
    )
    db.add(delivery)
    db.flush()
    audit(
        AuditAction.DELIVERY_CREATE,
        actor.user,
        object_type=AuditObjectType.QUERY,
        object_id=query.id,
        object_name=query.name,
        detail={"delivery_id": delivery.id, **_config(delivery)},
    )
    return _out(delivery, None)


@router.put(
    "/{delivery_id}",
    response_model=DeliveryOut,
    summary="Cambiar un envío",
    responses={422: {"model": ErrorResponse}},
)
def update_delivery(  # noqa: PLR0917 (ruta, cuerpo y dependencias)
    query_id: int,
    delivery_id: int,
    body: DeliveryIn,
    db: SessionDep,
    settings: SettingsDep,
    audit: AuditDep,
    actor: QueryEditor,
    _: DeliveryManager,
) -> DeliveryOut:
    query = _query(db, query_id)
    delivery = _delivery(db, query_id, delivery_id)
    before = _config(delivery)
    delivery.target = _target_for(db, body)
    delivery.options = _validated(body, query, settings.mail)
    delivery.name = body.name.strip()
    delivery.kind = body.kind
    delivery.export_format = body.export_format
    delivery.file_name = (body.file_name or "").strip() or None
    delivery.enabled = body.enabled
    delivery.skip_empty = body.skip_empty
    db.flush()
    after = _config(delivery)
    audit(
        AuditAction.DELIVERY_UPDATE,
        actor.user,
        object_type=AuditObjectType.QUERY,
        object_id=query.id,
        object_name=query.name,
        detail={
            "delivery_id": delivery.id,
            "changes": {
                k: {"before": before[k], "after": v} for k, v in after.items() if before[k] != v
            },
        },
    )
    return _out(delivery, _last_runs(db, [delivery.id]).get(delivery.id))


@router.delete(
    "/{delivery_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar un envío",
    description="Borra también su historial de entregas y los ficheros de sus enlaces públicos.",
)
def delete_delivery(  # noqa: PLR0917 (ruta y dependencias)
    request: Request,
    query_id: int,
    delivery_id: int,
    db: SessionDep,
    audit: AuditDep,
    actor: QueryEditor,
    _: DeliveryManager,
) -> None:
    query = _query(db, query_id)
    delivery = _delivery(db, query_id, delivery_id)
    storage: Storage = request.app.state.storage
    runs = db.scalars(select(DeliveryRun).where(DeliveryRun.delivery_id == delivery.id))
    for run in runs:
        links.revoke(storage, run)
        db.delete(run)
    audit(
        AuditAction.DELIVERY_DELETE,
        actor.user,
        object_type=AuditObjectType.QUERY,
        object_id=query.id,
        object_name=query.name,
        detail={"delivery_id": delivery.id, **_config(delivery)},
    )
    db.delete(delivery)
    db.flush()


@router.get(
    "/runs",
    response_model=list[DeliveryRunOut],
    summary="Historial de entregas",
    description="Las más recientes primero, de todos los envíos de la consulta.",
)
def list_runs(
    query_id: int,
    db: SessionDep,
    _: QueryEditor,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    delivery_id: int | None = None,
) -> list[DeliveryRunOut]:
    _query(db, query_id)
    stmt = (
        select(DeliveryRun)
        .join(QueryDelivery, QueryDelivery.id == DeliveryRun.delivery_id)
        .where(QueryDelivery.query_id == query_id)
    )
    if delivery_id is not None:
        stmt = stmt.where(DeliveryRun.delivery_id == delivery_id)
    runs = db.scalars(stmt.order_by(DeliveryRun.id.desc()).limit(limit))
    return [DeliveryRunOut.of(r) for r in runs]


@router.delete(
    "/runs/{run_id}/link",
    response_model=DeliveryRunOut,
    summary="Revocar el enlace público de una entrega",
    description="Borra el fichero: el enlace del correo deja de funcionar (responde 410).",
)
def revoke_link(  # noqa: PLR0917 (ruta y dependencias)
    request: Request,
    query_id: int,
    run_id: int,
    db: SessionDep,
    audit: AuditDep,
    actor: QueryEditor,
    _: DeliveryManager,
) -> DeliveryRunOut:
    query = _query(db, query_id)
    run = db.get(DeliveryRun, run_id)
    if run is None or run.delivery.query_id != query_id or run.link_hash is None:
        raise NotFoundError("La entrega no tiene enlace")
    if links.revoke(request.app.state.storage, run):
        audit(
            AuditAction.DELIVERY_LINK_REVOKE,
            actor.user,
            object_type=AuditObjectType.QUERY,
            object_id=query.id,
            object_name=query.name,
            detail={"delivery_id": run.delivery_id, "run_id": run.id, "file": run.file_name},
        )
    db.flush()
    return DeliveryRunOut.of(run)


@router.post(
    "/runs/{run_id}/resend",
    response_model=DeliveryRunOut,
    status_code=HTTPStatus.ACCEPTED,
    summary="Reenviar una entrega",
    description="Repite la entrega con el mismo resultado (el de la ejecución planificada) y la "
    "configuración actual del envío. Crea una entrega nueva «en cola»; la original no cambia. "
    "409 si la entrega aún está en curso o el resultado ya no existe.",
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def resend_run(  # noqa: PLR0917 (ruta y dependencias)
    request: Request,
    query_id: int,
    run_id: int,
    db: SessionDep,
    audit: AuditDep,
    actor: QueryEditor,
    _: DeliveryManager,
) -> DeliveryRunOut:
    query = _query(db, query_id)
    original = db.get(DeliveryRun, run_id)
    if original is None or original.delivery.query_id != query_id:
        raise NotFoundError("La entrega no existe")
    if original.status in {DeliveryStatus.QUEUED, DeliveryStatus.RUNNING}:
        raise ConflictError("La entrega aún no ha terminado", code="in_progress")
    if original.delivery.kind not in SUPPORTED_KINDS:
        raise ConflictError("Este tipo de envío no se puede entregar", code="unsupported")
    snapshot = db.get(DatasetSnapshot, original.snapshot_id)
    if snapshot is None or snapshot.status != SnapshotStatus.SUCCESS:
        raise ConflictError(
            "El resultado de esa ejecución ya no existe (lo ha borrado la retención)",
            code="snapshot_gone",
        )
    run = DeliveryRun(
        delivery_id=original.delivery_id,
        snapshot_id=original.snapshot_id,
        status=DeliveryStatus.QUEUED,
        attempt=0,
        created_at=utcnow(),
        truncated=False,
        link_downloads=0,
        triggered_by=actor.user.username,
    )
    db.add(run)
    db.flush()
    audit(
        AuditAction.DELIVERY_RESEND,
        actor.user,
        object_type=AuditObjectType.QUERY,
        object_id=query.id,
        object_name=query.name,
        detail={
            "delivery_id": run.delivery_id,
            "delivery": original.delivery.name,
            "run_id": run.id,
            "resent_run_id": original.id,
            "snapshot_id": run.snapshot_id,
        },
    )
    out = DeliveryRunOut.of(run)
    db.commit()  # el worker debe verla al recibir el mensaje
    jobs: Jobs = request.app.state.jobs
    jobs.enqueue_deliveries([run.id])
    return out
