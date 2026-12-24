"""Datasets del sistema: la auditoría como dataset para el cuadro de uso de la aplicación.

El dataset ``audit`` (lo crea la migración 0018) se regenera entero con los eventos de los últimos
``CM_AUDIT__DATASET_DAYS`` días: lo hace el planificador activo según ``CM_AUDIT__DATASET_CRON`` y
también ``POST /audit/usage/refresh``. Se aplana el detalle JSON de los eventos en columnas útiles
para agregar (filas, formato, origen, código HTTP…).
"""

from __future__ import annotations

import datetime as dt
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.datasets.retention import RetentionPolicy
from cuadro_mando.datasets.snapshots import new_snapshot, prune, snapshot_path
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import AuditEvent, Dataset, SnapshotStatus
from cuadro_mando.db.types import utcnow
from cuadro_mando.queries.service import column_type

log = structlog.get_logger(__name__)

AUDIT_KEY = "audit"
USAGE_KEY = "usage"
KEEP_SNAPSHOTS = 2
_BATCH = 10_000


@dataclass(frozen=True, slots=True)
class SystemColumn:
    name: str
    type: pa.DataType
    label: str
    format: str | None = None


AUDIT_COLUMNS = [
    SystemColumn("occurred_at", pa.timestamp("us", tz="UTC"), "Fecha y hora"),
    SystemColumn("day", pa.date32(), "Día"),
    SystemColumn("username", pa.string(), "Usuario"),
    SystemColumn("action", pa.string(), "Acción"),
    SystemColumn("category", pa.string(), "Tipo de uso"),
    SystemColumn("result", pa.string(), "Resultado"),
    SystemColumn("object_type", pa.string(), "Tipo de objeto"),
    SystemColumn("object_id", pa.string(), "Id del objeto"),
    SystemColumn("object_name", pa.string(), "Objeto"),
    SystemColumn("duration_ms", pa.int64(), "Duración (ms)", "number:0"),
    SystemColumn("rows", pa.int64(), "Filas", "number:0"),
    SystemColumn("format", pa.string(), "Formato"),
    SystemColumn("trigger", pa.string(), "Origen"),
    SystemColumn("model", pa.string(), "Modelo LLM"),
    SystemColumn("tokens", pa.int64(), "Tokens LLM", "number:0"),
    SystemColumn("http_status", pa.int64(), "Código HTTP"),
    SystemColumn("error", pa.string(), "Error"),
]
AUDIT_META = {c.name: {"label": c.label, "format": c.format} for c in AUDIT_COLUMNS}

# Agrupación de las acciones en tipos de uso, para el cuadro.
_CATEGORIES = {
    "auth.login": "Acceso",
    "auth.logout": "Acceso",
    "dashboard.view": "Visualización",
    "dashboard.export": "Descarga",
    "dataset.download": "Descarga",
    "dataset.export": "Descarga",
    "audit.export": "Descarga",
    "query.run": "Ejecución",
    "query.execute": "Ejecución",
    "query.preview": "Ejecución",
    "api.call": "API",
    "llm.request": "LLM",
    "delivery.send": "Envío",
    "delivery.download": "Descarga",
}


def category(action: str) -> str:
    return _CATEGORIES.get(action, "Administración")


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _text(value: Any, size: int = 500) -> str | None:
    return str(value)[:size] if value not in (None, "") else None


def audit_row(event: AuditEvent, zone: ZoneInfo) -> dict[str, Any]:
    """Fila del dataset para un evento (con el detalle aplanado; el día, en la zona local)."""
    detail = event.detail or {}
    return {
        "occurred_at": event.occurred_at,
        "day": event.occurred_at.astimezone(zone).date(),
        "username": event.username,
        "action": event.action,
        "category": category(event.action),
        "result": event.result,
        "object_type": event.object_type,
        "object_id": event.object_id,
        "object_name": event.object_name,
        "duration_ms": event.duration_ms,
        "rows": _int(detail.get("rows")),
        "format": _text(detail.get("format"), 16),
        "trigger": _text(detail.get("trigger"), 16),
        "model": _text(detail.get("model"), 100),
        "tokens": _int(detail.get("total_tokens")),
        "http_status": _int(detail.get("status")),
        "error": _text(detail.get("error") or detail.get("reason")),
    }


def _batches(db: Session, since: dt.datetime, zone: ZoneInfo) -> Iterator[pa.RecordBatch]:
    schema = pa.schema([pa.field(c.name, c.type) for c in AUDIT_COLUMNS])
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.occurred_at >= since)
        .order_by(AuditEvent.occurred_at, AuditEvent.id)
        .execution_options(yield_per=_BATCH)
    )
    rows: list[dict[str, Any]] = []
    for event in db.scalars(stmt):
        rows.append(audit_row(event, zone))
        if len(rows) >= _BATCH:
            yield pa.RecordBatch.from_pylist(rows, schema=schema)
            rows = []
    yield pa.RecordBatch.from_pylist(rows, schema=schema)


def audit_dataset(db: Session) -> Dataset | None:
    return db.scalar(select(Dataset).where(Dataset.system_key == AUDIT_KEY))


def refresh_audit_dataset(
    db: Session, storage: Storage, days: int, timezone: str, actor: str | None = None
) -> Dataset | None:
    """Regenera el dataset de auditoría con los eventos de los últimos ``days`` días (sin commit).

    Devuelve el dataset, o ``None`` si no existe (migración sin aplicar).
    """
    dataset = audit_dataset(db)
    if dataset is None:
        return None
    start = time.perf_counter()
    snapshot = new_snapshot(dataset, "schedule" if actor is None else "manual", actor)
    db.add(snapshot)
    db.flush()
    path = snapshot_path(dataset.id, snapshot.id)
    schema = pa.schema([pa.field(c.name, c.type) for c in AUDIT_COLUMNS])
    temp = storage.temp_path(path)
    sink = storage.open_output(temp)
    count = 0
    try:
        with pq.ParquetWriter(sink, schema, compression="zstd") as writer:
            for batch in _batches(db, utcnow() - dt.timedelta(days=days), ZoneInfo(timezone)):
                writer.write_batch(batch)
                count += batch.num_rows
        sink.close()
        storage.commit(temp, path)
    except BaseException:
        sink.close()
        storage.delete(temp)
        raise
    snapshot.status = SnapshotStatus.SUCCESS
    snapshot.path = path
    snapshot.row_count = count
    snapshot.size_bytes = storage.size(path)
    snapshot.columns = [
        {"name": c.name, "type": column_type(c.type), "source_type": None} for c in AUDIT_COLUMNS
    ]
    snapshot.finished_at = utcnow()
    snapshot.duration_ms = round((time.perf_counter() - start) * 1000)
    dataset.current_snapshot_id = snapshot.id
    db.flush()
    prune(db, storage, dataset, RetentionPolicy(last=KEEP_SNAPSHOTS))
    log.info("dataset_auditoria_actualizado", eventos=count, dias=days)
    return dataset
