"""Entregas de los envíos (#100): fichero desde el snapshot, envío, historial y auditoría.

- Tras una ejecución **planificada** correcta, ``queue_runs`` crea una entrega «en cola» por cada
  envío activo; el worker las hace con ``run_delivery`` (actor ``deliver``), que se reintenta si
  el fallo es pasajero.
- El fichero sale del snapshot con el mismo código que las descargas (etiquetas y formatos de las
  columnas), hasta ``CM_DATASETS__EXPORT_MAX_ROWS`` filas.
- En el correo, si el fichero supera el tamaño máximo de los adjuntos, se guarda en el
  almacenamiento y el correo lleva un **enlace público** con caducidad (``links``).
- Si la ejecución planificada falla del todo, ``notify_failure`` avisa a las direcciones de
  «avisar si falla» de sus envíos.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import tempfile
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from pydantic import ValidationError
from sqlalchemy import select, true
from sqlalchemy.orm import Session

from cuadro_mando.audit import AuditAction, AuditContext, AuditObjectType, AuditResult, record
from cuadro_mando.config import Settings
from cuadro_mando.crypto import SecretBox
from cuadro_mando.datasets.export import ExportFormat, ExportStats
from cuadro_mando.datasets.exporting import export_columns, file_name, iter_bytes
from cuadro_mando.datasets.query import DataPolicy, DatasetQuery, open_stream
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import (
    Dataset,
    DatasetSnapshot,
    DeliveryKind,
    DeliveryRun,
    DeliveryStatus,
    QueryDelivery,
    SavedQuery,
    SnapshotStatus,
)
from cuadro_mando.db.types import utcnow
from cuadro_mando.deliveries import links, targets
from cuadro_mando.deliveries.mail import Attachment, MailError, build_message, check_addresses, send
from cuadro_mando.deliveries.options import (
    DEFAULT_SUBJECT,
    CommonOptions,
    EmailOptions,
    FileOptions,
)
from cuadro_mando.deliveries.templates import (
    Mode,
    TemplateContext,
    TemplateError,
    render,
    render_folder,
)

log = structlog.get_logger(__name__)

SUPPORTED_KINDS = frozenset({DeliveryKind.EMAIL, *targets.TARGET_KINDS})
"""Tipos que ya se pueden entregar (el resto llega en las fases siguientes de #100)."""

FILE_KINDS = frozenset({DeliveryKind.SMB, DeliveryKind.FTP, DeliveryKind.SFTP})
"""Tipos que dejan el fichero en una carpeta (con subcarpeta opcional)."""

ZIP_MEDIA_TYPE = "application/zip"


class DeliveryError(Exception):
    """La entrega no se ha hecho. Con ``retry``, el fallo es pasajero y se reintenta."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.retry = retry


def options_model(kind: DeliveryKind) -> type[CommonOptions]:
    if kind == DeliveryKind.EMAIL:
        return EmailOptions
    if kind in FILE_KINDS:
        return FileOptions
    return CommonOptions


def options_for(delivery: QueryDelivery) -> CommonOptions:
    """Opciones del envío según su tipo."""
    model = options_model(DeliveryKind(delivery.kind))
    try:
        return model.model_validate(delivery.options or {})
    except ValidationError as exc:
        raise DeliveryError(f"Opciones del envío no válidas: {exc}") from exc


# --- Encolar --------------------------------------------------------------------------------------


def queue_runs(db: Session, snapshot: DatasetSnapshot, query_id: int) -> list[int]:
    """Crea las entregas «en cola» del snapshot (una por envío activo) y devuelve sus id."""
    deliveries = db.scalars(
        select(QueryDelivery)
        .where(QueryDelivery.query_id == query_id, QueryDelivery.enabled == true())
        .order_by(QueryDelivery.id)
    )
    runs = [
        DeliveryRun(
            delivery_id=d.id,
            snapshot_id=snapshot.id,
            status=DeliveryStatus.QUEUED,
            attempt=0,
            created_at=utcnow(),
            truncated=False,
            link_downloads=0,
        )
        for d in deliveries
        if d.kind in SUPPORTED_KINDS
    ]
    db.add_all(runs)
    db.flush()
    return [r.id for r in runs]


# --- Fichero -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BuiltFile:
    name: str
    path: Path
    media_type: str
    rows: int
    truncated: bool

    @property
    def size(self) -> int:
        return self.path.stat().st_size


def local_time(when: dt.datetime | None, timezone: str) -> dt.datetime:
    return (when or utcnow()).astimezone(ZoneInfo(timezone))


def context_for(
    query: SavedQuery, snapshot: DatasetSnapshot, timezone: str, rows: int | None = None
) -> TemplateContext:
    return TemplateContext(
        query=query.name,
        when=local_time(snapshot.finished_at or snapshot.started_at, timezone),
        rows=snapshot.row_count if rows is None else rows,
        params=dict(snapshot.parameters or {}),
    )


def base_name(delivery: QueryDelivery, ctx: TemplateContext, fmt: ExportFormat) -> str:
    """Nombre del fichero sin extensión: la plantilla del envío o el de las descargas."""
    if delivery.file_name:
        return render(delivery.file_name, ctx, Mode.FILE)
    return file_name(ctx.query, fmt, ctx.when).removesuffix(f".{fmt.value}")


@contextlib.contextmanager
def build_file(  # noqa: PLR0917 (lo que hace falta para generar el fichero)
    db: Session,
    storage: Storage,
    settings: Settings,
    delivery: QueryDelivery,
    snapshot: DatasetSnapshot,
    ctx: TemplateContext,
    options: CommonOptions,
) -> Iterator[BuiltFile]:
    """Fichero del envío en un temporal local (se borra al salir)."""
    if snapshot.path is None:
        raise DeliveryError("El resultado ya no existe (lo ha borrado la retención)")
    dataset = db.get(Dataset, snapshot.dataset_id)
    if dataset is None:
        raise DeliveryError("El dataset de la consulta ya no existe")
    fmt = ExportFormat(delivery.export_format)
    cfg = settings.datasets
    max_rows = cfg.export_max_rows
    stream = open_stream(
        storage.dataset(snapshot.path),
        DatasetQuery(limit=max_rows),
        cfg,
        max_rows=max_rows,
        policy=DataPolicy(),
    )
    columns = export_columns(dataset, stream.schema)
    stats = ExportStats()
    name = base_name(delivery, ctx, fmt)
    with tempfile.TemporaryDirectory(prefix="cuadro-mando-envio-") as tmp:
        data = Path(tmp) / f"{name}.{fmt.value}"
        with data.open("wb") as f:
            for chunk in iter_bytes(
                fmt, columns, stream.batches(), stats, csv_delimiter=options.csv_delimiter
            ):
                f.write(chunk)
        rows = stats.rows
        truncated = stats.truncated or bool(snapshot.truncated) or rows >= max_rows
        if options.zip:
            packed = Path(tmp) / f"{name}.zip"
            with zipfile.ZipFile(packed, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(data, arcname=data.name)
            data.unlink()
            yield BuiltFile(packed.name, packed, ZIP_MEDIA_TYPE, rows, truncated)
        else:
            yield BuiltFile(data.name, data, fmt.media_type, rows, truncated)


def _human_size(size: int) -> str:
    if size < 1024 * 1024:
        return f"{max(1, round(size / 1024))} KB"
    return f"{size / (1024 * 1024):.1f} MB".replace(".", ",")


# --- Correo -------------------------------------------------------------------------------------


def _send_email(  # noqa: PLR0917 (las piezas del correo)
    storage: Storage,
    settings: Settings,
    run: DeliveryRun,
    options: EmailOptions,
    ctx: TemplateContext,
    built: BuiltFile,
) -> dict[str, Any]:
    mail = settings.mail
    problems = check_addresses(mail, options.recipients)
    if problems:
        raise DeliveryError("; ".join(problems))
    subject = render(options.subject or DEFAULT_SUBJECT, ctx, Mode.SUBJECT)
    body = render(options.body, ctx, Mode.TEXT).rstrip()
    detail: dict[str, Any] = {
        "to": options.to,
        "cc": options.cc,
        "bcc": options.bcc,
        "subject": subject,
    }
    attachment = None
    size = built.size
    if size <= mail.max_attachment_mb * 1024 * 1024:
        attachment = Attachment(built.name, built.path.read_bytes(), built.media_type)
        body += f"\n\nSe adjunta el fichero {built.name} ({_human_size(size)})."
        detail["attached"] = True
    else:
        if not mail.public_url:
            raise DeliveryError(
                f"El fichero ({_human_size(size)}) supera el tamaño máximo de los adjuntos "
                f"({mail.max_attachment_mb} MB) y no hay URL pública para enviar un enlace "
                "(Administración → Configuración → Correo)"
            )
        link = links.publish(storage, run, built.path, built.name, mail.link_days)
        url = f"{mail.public_url}{links.URL_PATH}{link.token}"
        until = local_time(link.expires_at, settings.worker.timezone).strftime("%d/%m/%Y")
        body += (
            f"\n\nEl fichero {built.name} ({_human_size(size)}) es demasiado grande para "
            f"adjuntarlo. Se puede descargar hasta el {until} en:\n\n{url}\n\n"
            "Cualquiera que tenga el enlace puede descargar el fichero: no lo reenvíes."
        )
        detail["attached"] = False
        detail["link_expires_at"] = link.expires_at.isoformat()
    if built.truncated:
        body += (
            f"\n\nAviso: el resultado tiene más filas de las que se pueden enviar; el fichero "
            f"lleva las primeras {built.rows}."
        )
    message = build_message(
        mail, to=options.to, cc=options.cc, subject=subject, body=body, attachment=attachment
    )
    try:
        send(mail, message, options.recipients)
    except MailError as exc:
        raise DeliveryError(str(exc), retry=exc.retry) from exc
    return detail


# --- Carpetas (SMB, FTP, SFTP) ------------------------------------------------------------------


def _send_file(  # noqa: PLR0917 (las piezas de la entrega)
    box: SecretBox,
    settings: Settings,
    delivery: QueryDelivery,
    options: FileOptions,
    ctx: TemplateContext,
    built: BuiltFile,
) -> dict[str, Any]:
    target = delivery.target
    if target is None:
        raise DeliveryError("El envío no tiene destino")
    folder = render_folder(options.folder, ctx)
    try:
        where = targets.upload(
            box,
            target,
            folder,
            built.path,
            built.name,
            settings.connections.connect_timeout_seconds,
        )
    except targets.TargetError as exc:
        raise DeliveryError(str(exc), retry=exc.retry) from exc
    return {"target": target.name, "target_id": target.id, "path": where}


# --- Entrega -------------------------------------------------------------------------------------


def run_delivery(
    db: Session,
    storage: Storage,
    settings: Settings,
    box: SecretBox,
    run_id: int,
    *,
    attempt: int = 1,
    final: bool = True,
) -> DeliveryRun | None:
    """Hace la entrega ``run_id``. Lanza ``DeliveryError`` con ``retry`` si conviene repetirla
    y no es el último intento (``final``); el historial queda al día en cualquier caso."""
    run = db.get(DeliveryRun, run_id)
    if run is None or run.status in {DeliveryStatus.SUCCESS, DeliveryStatus.SKIPPED}:
        return run
    delivery = run.delivery
    query = delivery.query
    run.status = DeliveryStatus.RUNNING
    run.attempt = attempt
    run.started_at = utcnow()
    run.error = None
    db.commit()
    snapshot = db.get(DatasetSnapshot, run.snapshot_id)
    retry = False
    try:
        if snapshot is None or snapshot.status != SnapshotStatus.SUCCESS:
            raise DeliveryError("El resultado ya no existe (lo ha borrado la retención)")  # noqa: TRY301
        options = options_for(delivery)
        ctx = context_for(query, snapshot, settings.worker.timezone)
        if delivery.skip_empty and not snapshot.row_count:
            run.status = DeliveryStatus.SKIPPED
            run.row_count = 0
            run.detail = {"reason": "empty"}
        else:
            with build_file(db, storage, settings, delivery, snapshot, ctx, options) as built:
                run.file_name = built.name
                run.row_count = built.rows
                run.size_bytes = built.size
                run.truncated = built.truncated
                if isinstance(options, EmailOptions):
                    run.detail = _send_email(storage, settings, run, options, ctx, built)
                elif isinstance(options, FileOptions):
                    run.detail = _send_file(box, settings, delivery, options, ctx, built)
                else:
                    raise DeliveryError(f"Tipo de envío aún no disponible: {delivery.kind}")  # noqa: TRY301
            run.status = DeliveryStatus.SUCCESS
    except (DeliveryError, TemplateError, OSError) as exc:
        retry = isinstance(exc, DeliveryError) and exc.retry and not final
        _failed(run, storage, str(exc), retry=retry)
    except Exception as exc:
        _failed(run, storage, f"Error inesperado: {exc}", retry=False)
        log.exception("entrega_error_inesperado", entrega=run.id)
    run.finished_at = utcnow()
    _audit(db, run, delivery, query)
    db.commit()
    log.info("entrega", entrega=run.id, envio=delivery.id, estado=run.status, intento=attempt)
    if retry:
        raise DeliveryError(run.error or "Fallo en la entrega", retry=True)
    return run


def _failed(run: DeliveryRun, storage: Storage, error: str, *, retry: bool) -> None:
    run.error = error[:2000]
    # Mientras quedan reintentos, la entrega sigue «en cola» con el último error.
    run.status = DeliveryStatus.QUEUED if retry else DeliveryStatus.FAILED
    if not retry:
        links.revoke(storage, run)


def _audit(db: Session, run: DeliveryRun, delivery: QueryDelivery, query: SavedQuery) -> None:
    ok = run.status in {DeliveryStatus.SUCCESS, DeliveryStatus.SKIPPED}
    event = record(
        db,
        AuditAction.DELIVERY_SEND,
        AuditContext(),
        username=run.triggered_by,
        result=AuditResult.SUCCESS if ok else AuditResult.FAILURE,
        object_type=AuditObjectType.QUERY,
        object_id=query.id,
        object_name=query.name,
        detail={
            "delivery_id": delivery.id,
            "delivery": delivery.name,
            "kind": delivery.kind,
            "run_id": run.id,
            "snapshot_id": run.snapshot_id,
            "status": run.status,
            "attempt": run.attempt,
            "file": run.file_name,
            "rows": run.row_count,
            "bytes": run.size_bytes,
            "truncated": run.truncated,
            "error": run.error,
            **(run.detail or {}),
        },
    )
    if run.started_at and run.finished_at:
        event.duration_ms = round((run.finished_at - run.started_at).total_seconds() * 1000)


# --- Avisos de fallo ---------------------------------------------------------------------------


def failure_recipients(db: Session, query_id: int) -> list[str]:
    """Direcciones de «avisar si falla» de los envíos activos de la consulta."""
    found: list[str] = []
    for delivery in db.scalars(
        select(QueryDelivery).where(
            QueryDelivery.query_id == query_id, QueryDelivery.enabled == true()
        )
    ):
        with contextlib.suppress(DeliveryError):
            found.extend(options_for(delivery).failure_emails)
    return list(dict.fromkeys(found))


def notify_failure(
    db: Session, settings: Settings, query: SavedQuery, error: str, when: dt.datetime | None = None
) -> list[str]:
    """Avisa por correo de que la ejecución planificada de ``query`` ha fallado del todo.

    No lanza: si el aviso no sale, queda en el registro y en la auditoría.
    """
    recipients = failure_recipients(db, query.id)
    mail = settings.mail
    if not recipients or not mail.enabled:
        return []
    allowed = [a for a in recipients if not check_addresses(mail, [a])]
    if not allowed:
        return []
    stamp = local_time(when, settings.worker.timezone).strftime("%d/%m/%Y %H:%M")
    body = (
        f"La ejecución planificada de la consulta «{query.name}» del {stamp} ha fallado tras "
        f"agotar los reintentos, así que hoy no se han hecho sus envíos.\n\nError: {error}\n"
    )
    if mail.public_url:
        body += f"\nHistorial de la consulta: {mail.public_url}/consultas/{query.id}\n"
    result, problem = AuditResult.SUCCESS, None
    try:
        message = build_message(
            mail,
            to=allowed,
            subject=f"Ha fallado la consulta planificada «{query.name}»",
            body=body,
        )
        send(mail, message, allowed)
    except MailError as exc:
        result, problem = AuditResult.FAILURE, str(exc)
        log.warning("aviso_fallo_no_enviado", consulta=query.id, error=problem)
    record(
        db,
        AuditAction.DELIVERY_SEND,
        AuditContext(),
        result=result,
        object_type=AuditObjectType.QUERY,
        object_id=query.id,
        object_name=query.name,
        detail={"kind": "failure_notice", "to": allowed, "error": problem},
    )
    db.commit()
    return allowed if result == AuditResult.SUCCESS else []
