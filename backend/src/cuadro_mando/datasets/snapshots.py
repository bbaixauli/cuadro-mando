"""Snapshots de consultas: ejecutar contra la fuente y escribir el resultado en Parquet por lotes.

El resultado nunca se carga entero en memoria: cada lote de la fuente (``QueryStream``) se escribe
en el fichero al llegar. Se escribe en una ruta temporal y se mueve al terminar (en S3, la
escritura ya es atómica al cerrar), así que un snapshot a medias nunca se lee.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.config import DatasetsSettings
from cuadro_mando.connections import RestPool
from cuadro_mando.connectors import rest
from cuadro_mando.connectors.errors import SourceError
from cuadro_mando.connectors.pool import ConnectionPool
from cuadro_mando.connectors.query import QueryLimits, QueryStream, execute
from cuadro_mando.datasets.retention import (
    Candidate,
    RetentionPolicy,
    RetentionReason,
    retained,
)
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import (
    Dataset,
    DatasetExport,
    DatasetKind,
    DatasetSnapshot,
    QuerySchedule,
    SavedQuery,
    SnapshotStatus,
)
from cuadro_mando.db.types import utcnow
from cuadro_mando.queries.params import ParameterBindingError, resolve_values
from cuadro_mando.queries.service import column_type, json_value
from cuadro_mando.queries.sql import bind
from cuadro_mando.tables.choices import load_parameters

log = structlog.get_logger(__name__)

UTC_ZONE = ZoneInfo("UTC")


class RunCancelledError(Exception):
    """La ejecución se canceló (la lanza el *callback* de progreso de ``materialize``)."""


OnBatch = Callable[[int], None]
"""Se llama tras escribir cada lote con las filas escritas hasta entonces; puede lanzar
``RunCancelledError`` para interrumpir la ejecución."""


@dataclass(frozen=True, slots=True)
class WriteResult:
    rows: int
    size_bytes: int
    truncated: bool
    columns: list[dict[str, Any]]


def unique_names(names: list[str]) -> list[str]:
    """Nombres de columna únicos (``id``, ``id_2``…): Parquet y DuckDB necesitan distinguirlos."""
    seen: set[str] = set()
    result = []
    for name in names:
        base = name or "columna"
        candidate, n = base, 1
        while candidate.lower() in seen:
            n += 1
            candidate = f"{base}_{n}"
        seen.add(candidate.lower())
        result.append(candidate)
    return result


def write_parquet(
    storage: Storage,
    path: str,
    stream: QueryStream,
    *,
    row_group_size: int = 100_000,
    on_batch: OnBatch | None = None,
) -> WriteResult:
    """Escribe el resultado de ``stream`` en ``path`` y devuelve filas, tamaño y columnas."""
    names = unique_names([c.name for c in stream.columns])
    temp = storage.temp_path(path)
    writer: pq.ParquetWriter | None = None
    sink = storage.open_output(temp)
    try:
        for batch in stream.batches():
            renamed = batch.rename_columns(names)
            if writer is None:
                writer = pq.ParquetWriter(sink, renamed.schema, compression="zstd")
            writer.write_batch(renamed, row_group_size=row_group_size)
            if on_batch is not None:
                on_batch(stream.rows)
        if writer is None:  # sin filas: fichero vacío con los tipos conocidos (o texto)
            fields = [
                pa.field(n, c.arrow_type or pa.string())
                for n, c in zip(names, stream.columns, strict=True)
            ]
            writer = pq.ParquetWriter(sink, pa.schema(fields), compression="zstd")
        schema = writer.schema
        writer.close()
        writer = None
        sink.close()
        storage.commit(temp, path)
    except BaseException:
        if writer is not None:
            writer.close()
        sink.close()
        storage.delete(temp)
        raise
    columns = [
        {"name": n, "type": column_type(f.type), "source_type": c.source_type}
        for n, f, c in zip(names, schema, stream.columns, strict=True)
    ]
    return WriteResult(stream.rows, storage.size(path), stream.truncated, columns)


def sql_hash(sql: str, values: Mapping[str, Any]) -> str:
    payload = json.dumps({"sql": sql, "values": values}, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def dataset_for_query(db: Session, query: SavedQuery) -> Dataset:
    dataset = db.scalar(select(Dataset).where(Dataset.query_id == query.id))
    if dataset is None:
        dataset = Dataset(kind=DatasetKind.QUERY, name=query.name, query=query)
        db.add(dataset)
        db.flush()
    elif dataset.name != query.name:
        dataset.name = query.name
    return dataset


def snapshot_path(dataset_id: int, snapshot_id: int) -> str:
    return f"datasets/{dataset_id}/snapshots/{snapshot_id}.parquet"


def delete_files(db: Session, storage: Storage, query: SavedQuery) -> None:
    """Borra los ficheros de los snapshots y exportaciones de la consulta (las filas caen en
    cascada)."""
    dataset = db.scalar(select(Dataset).where(Dataset.query_id == query.id))
    if dataset is None:
        return
    for path in db.scalars(
        select(DatasetSnapshot.path).where(
            DatasetSnapshot.dataset_id == dataset.id, DatasetSnapshot.path.is_not(None)
        )
    ):
        if path:
            storage.delete(path)
    for path in db.scalars(
        select(DatasetExport.path).where(
            DatasetExport.dataset_id == dataset.id, DatasetExport.path.is_not(None)
        )
    ):
        if path:
            storage.delete(path)


def retention_for(
    db: Session, query: SavedQuery, settings: DatasetsSettings, default_timezone: str
) -> tuple[RetentionPolicy, ZoneInfo]:
    """Política de retención de la consulta (la suya o la general) y la zona horaria en que se
    cuentan los días: la de su planificación o ``default_timezone``."""
    policy = RetentionPolicy.from_json(query.retention) if query.retention else settings.retention()
    timezone = db.scalar(select(QuerySchedule.timezone).where(QuerySchedule.query_id == query.id))
    return policy, ZoneInfo(timezone or default_timezone)


def _by_age(db: Session, dataset: Dataset) -> list[DatasetSnapshot]:
    return list(
        db.scalars(
            select(DatasetSnapshot)
            .where(DatasetSnapshot.dataset_id == dataset.id)
            .order_by(DatasetSnapshot.started_at.desc(), DatasetSnapshot.id.desc())
        )
    )


def retention_reasons(
    snapshots: list[DatasetSnapshot], policy: RetentionPolicy, tz: ZoneInfo
) -> dict[int, set[RetentionReason]]:
    """Por qué se conserva cada snapshot correcto de ``snapshots`` (ver ``retention.retained``)."""
    return retained(
        (
            Candidate(s.id, s.started_at)
            for s in snapshots
            if s.status == SnapshotStatus.SUCCESS and s.path
        ),
        policy,
        tz,
    )


def dataset_retention(
    db: Session, dataset: Dataset, settings: DatasetsSettings, default_timezone: str
) -> dict[int, set[RetentionReason]]:
    """Razones de conservación de los snapshots de un dataset de consulta (vacío para los
    demás, que conservan solo los últimos)."""
    if dataset.query is None:
        return {}
    policy, tz = retention_for(db, dataset.query, settings, default_timezone)
    return retention_reasons(_by_age(db, dataset), policy, tz)


def prune(
    db: Session,
    storage: Storage,
    dataset: Dataset,
    policy: RetentionPolicy,
    tz: ZoneInfo = UTC_ZONE,
) -> int:
    """Borra los snapshots correctos que no conserva ``policy`` (nunca el actual), y los fallidos
    o cancelados anteriores al más antiguo de los ``policy.last`` últimos correctos. Devuelve
    cuántos ha borrado."""
    snapshots = _by_age(db, dataset)
    keep = set(retention_reasons(snapshots, policy, tz))
    if dataset.current_snapshot_id is not None:
        keep.add(dataset.current_snapshot_id)
    ok = [s for s in snapshots if s.status == SnapshotStatus.SUCCESS]
    recent = ok[: max(policy.last, 1)]
    oldest = recent[-1].started_at if recent else None
    removed = 0
    for snapshot in snapshots:
        if snapshot.id in keep or snapshot.status in {
            SnapshotStatus.RUNNING,
            SnapshotStatus.QUEUED,
        }:
            continue
        if snapshot.status in {SnapshotStatus.FAILED, SnapshotStatus.CANCELLED} and (
            oldest is None or snapshot.started_at >= oldest
        ):
            continue
        if snapshot.path:
            storage.delete(snapshot.path)
        db.delete(snapshot)
        removed += 1
    return removed


def new_snapshot(
    dataset: Dataset,
    trigger: str,
    triggered_by: str | None,
    status: SnapshotStatus = SnapshotStatus.RUNNING,
) -> DatasetSnapshot:
    return DatasetSnapshot(
        dataset_id=dataset.id,
        status=status,
        started_at=utcnow(),
        trigger_type=trigger,
        triggered_by=triggered_by,
        truncated=False,
        attempt=1,
    )


def queue_snapshot(
    db: Session, query: SavedQuery, trigger: str, triggered_by: str | None
) -> DatasetSnapshot:
    """Snapshot «en cola» para una ejecución que hará un worker (se ve en el historial)."""
    snapshot = new_snapshot(
        dataset_for_query(db, query), trigger, triggered_by, status=SnapshotStatus.QUEUED
    )
    db.add(snapshot)
    db.flush()
    return snapshot


@contextmanager
def _open_stream(
    pool: ConnectionPool | RestPool, sql: str, values: Mapping[str, Any], limits: QueryLimits
) -> Iterator[QueryStream]:
    """Resultado de la consulta: de la BBDD (con una conexión del pool) o de la fuente REST."""
    if isinstance(pool, RestPool):
        yield rest.execute(pool.source, rest.parse_request(sql), values, limits)
        return
    engine = pool.params.engine
    bound = bind(sql, engine, values)
    with pool.connection() as conn:
        yield execute(conn, engine, bound.sql, bound.params, limits)


def materialize(
    db: Session,
    storage: Storage,
    pool: ConnectionPool | RestPool,
    query: SavedQuery,
    values: Mapping[str, Any],
    *,
    limits: QueryLimits,
    settings: DatasetsSettings,
    trigger: str = "manual",
    triggered_by: str | None = None,
    snapshot: DatasetSnapshot | None = None,
    attempt: int = 1,
    on_batch: OnBatch | None = None,
    timezone: str = "UTC",
) -> DatasetSnapshot:
    """Ejecuta ``query`` y guarda el resultado como snapshot de su dataset.

    ``snapshot`` es uno ya creado «en cola» (ver ``queue_snapshot``); sin él se crea. Hace *commit*
    al empezar (el snapshot pasa a «en curso») y al terminar. Si falla, el snapshot queda como
    fallido con el error y el dataset sigue sirviendo el anterior; si ``on_batch`` lanza
    ``RunCancelledError``, queda como cancelado. Después aplica la retención de la consulta
    (``timezone`` es la zona horaria por defecto para contar los días).
    """
    engine = pool.params.engine
    parameters = load_parameters(db, query.parameters)
    dataset = dataset_for_query(db, query)
    if snapshot is None:
        snapshot = new_snapshot(dataset, trigger, triggered_by)
        db.add(snapshot)
    snapshot.status = SnapshotStatus.RUNNING
    snapshot.started_at = utcnow()
    snapshot.attempt = attempt
    db.commit()
    start = time.perf_counter()
    try:
        resolved = resolve_values(parameters, values, engine)
        stored = {k: json_value(v) for k, v in resolved.items()}
        snapshot.parameters = stored
        snapshot.query_version = query.version
        snapshot.sql_hash = sql_hash(query.sql_text, stored)
        path = snapshot_path(dataset.id, snapshot.id)
        with _open_stream(pool, query.sql_text, resolved, limits) as stream:
            result = write_parquet(
                storage,
                path,
                stream,
                row_group_size=settings.write_row_group_size,
                on_batch=on_batch,
            )
    except RunCancelledError as exc:
        snapshot.status = SnapshotStatus.CANCELLED
        snapshot.error = str(exc)[:2000] or "Cancelada"
        log.info("snapshot_cancelado", dataset=dataset.id)
    except Exception as exc:
        snapshot.status = SnapshotStatus.FAILED
        message = str(exc) if isinstance(exc, ParameterBindingError) else SourceError(exc).message
        snapshot.error = message[:2000]
        log.warning("snapshot_fallido", dataset=dataset.id, error=snapshot.error)
    else:
        snapshot.status = SnapshotStatus.SUCCESS
        snapshot.path = path
        snapshot.row_count = result.rows
        snapshot.size_bytes = result.size_bytes
        snapshot.truncated = result.truncated
        snapshot.columns = result.columns
        dataset.current_snapshot_id = snapshot.id
        log.info("snapshot", dataset=dataset.id, filas=result.rows, bytes=result.size_bytes)
    snapshot.finished_at = utcnow()
    snapshot.duration_ms = round((time.perf_counter() - start) * 1000)
    db.flush()
    prune(db, storage, dataset, *retention_for(db, query, settings, timezone))
    db.commit()
    return snapshot
