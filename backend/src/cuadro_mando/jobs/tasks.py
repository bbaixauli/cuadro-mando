"""Ejecución de consultas en workers (Dramatiq sobre Redis).

- ``Jobs`` crea el broker y los actores sin estado global, así la API, el planificador, los
  workers y las pruebas configuran cada uno el suyo.
- ``run_query`` materializa la consulta en un snapshot (``datasets.snapshots.materialize``). Si la
  fuente falla, se reintenta con espera creciente (``CM_WORKER__MIN/MAX_BACKOFF_SECONDS``) hasta
  los reintentos de la planificación; cada intento queda en el historial.
- La concurrencia por conexión se limita entre **todos** los workers con un semáforo en Redis
  (``max_concurrency`` de la conexión). Si está llena, el mensaje se vuelve a encolar un poco
  después, sin gastar reintentos.
- **Progreso y cancelación**: tras cada lote escrito, el worker publica las filas en Redis
  (``cm:progreso:<snapshot>``) y mira si se ha pedido cancelar la consulta
  (``cm:cancelar:<consulta>``, con la hora de la petición). Se cancelan las ejecuciones encoladas
  antes de esa hora, también sus reintentos pendientes. Una consulta que aún no ha devuelto el
  primer lote termina al llegar este o al agotar su tiempo máximo.
- **Envíos** (#100): tras una ejecución planificada correcta, ``deliver`` hace cada entrega de los
  envíos de la consulta (con sus propios reintentos). Si la ejecución planificada falla del todo,
  se avisa por correo a quien lo haya pedido en sus envíos.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import dramatiq
import redis
import structlog
from dramatiq.brokers.redis import RedisBroker
from dramatiq.middleware import CurrentMessage
from dramatiq.rate_limits import ConcurrentRateLimiter
from dramatiq.rate_limits.backends import RedisBackend
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from cuadro_mando.audit import AuditAction, AuditContext, AuditObjectType, AuditResult, record
from cuadro_mando.config import Settings
from cuadro_mando.connections import pool_for, query_limits
from cuadro_mando.connectors.pool import PoolRegistry
from cuadro_mando.crypto import SecretBox
from cuadro_mando.datasets.exporting import run_export
from cuadro_mando.datasets.snapshots import (
    OnBatch,
    RunCancelledError,
    dataset_for_query,
    materialize,
    new_snapshot,
)
from cuadro_mando.datasets.storage import Storage, storage_from_settings
from cuadro_mando.db.engine import engine_from_settings, session_factory
from cuadro_mando.db.models import (
    DatasetExport,
    DatasetSnapshot,
    QuerySchedule,
    SavedQuery,
    SnapshotStatus,
)
from cuadro_mando.db.types import utcnow
from cuadro_mando.deliveries import links
from cuadro_mando.deliveries.service import (
    DeliveryError,
    notify_failure,
    queue_runs,
    run_delivery,
)
from cuadro_mando.runtime_settings import SettingsProvider

log = structlog.get_logger(__name__)

# Las consultas pueden tardar horas: el límite real es el tiempo máximo de la conexión.
ACTOR_TIME_LIMIT_MS = 24 * 3600 * 1000


PROGRESS_TTL_SECONDS = 24 * 3600
CANCEL_TTL_SECONDS = 24 * 3600


def progress_key(snapshot_id: int) -> str:
    return f"cm:progreso:{snapshot_id}"


def cancel_key(query_id: int) -> str:
    return f"cm:cancelar:{query_id}"


class SourceFailedError(Exception):
    """La ejecución ha fallado en la fuente: Dramatiq la reintenta con espera creciente."""


@dataclass
class WorkerContext:
    """Recursos de un proceso worker, creados al primer uso."""

    settings: Settings
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _engine: Engine | None = None
    _sessions: sessionmaker[Session] | None = None
    _storage: Storage | None = None
    _pools: PoolRegistry | None = None
    _box: SecretBox | None = None
    acquire_timeout: float | None = None
    """Espera por una conexión libre de la administración; ``None``, la del entorno."""

    def set_acquire_timeout(self, seconds: float) -> None:
        self.acquire_timeout = seconds
        if self._pools is not None:
            self._pools.set_acquire_timeout(seconds)

    def _init(self) -> None:
        with self._lock:
            if self._engine is not None:
                return
            self._engine = engine_from_settings(self.settings.database)
            self._sessions = session_factory(self._engine)
            self._storage = storage_from_settings(self.settings.storage)
            self._pools = PoolRegistry(
                acquire_timeout=self.acquire_timeout
                if self.acquire_timeout is not None
                else self.settings.connections.pool_acquire_timeout_seconds,
                idle_seconds=self.settings.connections.pool_idle_seconds,
            )
            self._box = SecretBox.from_settings(self.settings.secrets)

    @contextlib.contextmanager
    def session(self) -> Iterator[Session]:
        self._init()
        assert self._sessions is not None  # noqa: S101
        with self._sessions() as db:
            yield db

    @property
    def storage(self) -> Storage:
        self._init()
        assert self._storage is not None  # noqa: S101
        return self._storage

    @property
    def pools(self) -> PoolRegistry:
        self._init()
        assert self._pools is not None  # noqa: S101
        return self._pools

    @property
    def box(self) -> SecretBox:
        self._init()
        assert self._box is not None  # noqa: S101
        return self._box

    def close(self) -> None:
        if self._pools is not None:
            self._pools.close_all()
        if self._engine is not None:
            self._engine.dispose()


class Jobs:
    """Broker de Dramatiq y actores de la aplicación."""

    def __init__(
        self,
        settings: Settings,
        *,
        context: WorkerContext | None = None,
        provider: SettingsProvider | None = None,
    ) -> None:
        url = settings.redis.url.get_secret_value()
        self.redis = redis.Redis.from_url(url, socket_timeout=10, socket_connect_timeout=5)
        self.broker = RedisBroker(client=self.redis)
        self.broker.add_middleware(CurrentMessage())
        self.limiter_backend = RedisBackend(client=self.redis)
        self.context = context or WorkerContext(settings)
        # La configuración de la administración (#98): la de la API, o una propia en el worker y
        # el planificador, que lee la BBDD con las sesiones del contexto.
        self.provider = provider or SettingsProvider(settings, self.context.session)
        self.provider.on_change(self._apply_runtime)
        cfg = settings.worker
        self.run_query = dramatiq.Actor(
            self._run_query,
            broker=self.broker,
            actor_name="run_query",
            queue_name=cfg.queue,
            priority=0,
            options={
                "max_retries": cfg.max_retries,
                "min_backoff": cfg.min_backoff_seconds * 1000,
                "max_backoff": cfg.max_backoff_seconds * 1000,
                "time_limit": ACTOR_TIME_LIMIT_MS,
                # Solo se reintentan los fallos de la fuente, no los errores de programación.
                "retry_when": self._should_retry,
            },
        )

        self.export_dataset = dramatiq.Actor(
            self._export_dataset,
            broker=self.broker,
            actor_name="export_dataset",
            queue_name=cfg.queue,
            priority=10,
            options={"max_retries": 0, "time_limit": ACTOR_TIME_LIMIT_MS},
        )

        self.deliver = dramatiq.Actor(
            self._deliver,
            broker=self.broker,
            actor_name="deliver",
            queue_name=cfg.queue,
            priority=5,
            options={
                "max_retries": cfg.max_retries,
                "min_backoff": cfg.min_backoff_seconds * 1000,
                "max_backoff": cfg.max_backoff_seconds * 1000,
                "time_limit": ACTOR_TIME_LIMIT_MS,
                "retry_when": self._should_retry,
            },
        )

    @property
    def settings(self) -> Settings:
        """Configuración efectiva (entorno + administración), al día."""
        return self.provider.current()

    def _apply_runtime(self, settings: Settings) -> None:
        self.context.set_acquire_timeout(settings.connections.pool_acquire_timeout_seconds)

    def _retry_options(self, max_retries: int | None) -> dict[str, Any]:
        """Reintentos del mensaje con la configuración actual (no la del arranque del actor)."""
        cfg = self.settings.worker
        return {
            "max_retries": cfg.max_retries if max_retries is None else max_retries,
            "min_backoff": cfg.min_backoff_seconds * 1000,
            "max_backoff": cfg.max_backoff_seconds * 1000,
        }

    # --- Encolar --------------------------------------------------------------------------------

    def enqueue_export(self, export_id: int) -> None:
        """Encola la preparación de una exportación grande (ya creada «en cola»)."""
        self.export_dataset.send(export_id)

    def enqueue_deliveries(self, run_ids: list[int]) -> None:
        """Encola las entregas (ya creadas «en cola»)."""
        options = self._retry_options(None)
        for run_id in run_ids:
            self.deliver.send_with_options(args=(run_id,), **options)

    def enqueue(
        self,
        query_id: int,
        snapshot_id: int,
        *,
        max_retries: int | None = None,
        values: dict[str, Any] | None = None,
    ) -> None:
        """Encola la ejecución del snapshot ``snapshot_id`` (ya creado «en cola»)."""
        options = self._retry_options(max_retries)
        self.run_query.send_with_options(
            args=(query_id, snapshot_id),
            kwargs={"values": values},
            **options,
        )

    # --- Progreso y cancelación -----------------------------------------------------------------

    def request_cancel(self, query_id: int, by: str) -> None:
        """Cancela las ejecuciones de ``query_id`` encoladas hasta ahora (y sus reintentos)."""
        payload = json.dumps({"at": int(time.time() * 1000), "by": by})
        self.redis.set(cancel_key(query_id), payload, ex=CANCEL_TTL_SECONDS)

    def cancelled_by(self, query_id: int, enqueued_ms: int) -> str | None:
        """Quién canceló la ejecución encolada en ``enqueued_ms``, o ``None`` si sigue viva."""
        raw = self.redis.get(cancel_key(query_id))
        if raw is None:
            return None
        data = json.loads(raw)
        return str(data["by"]) if int(data["at"]) >= enqueued_ms else None

    def progress(self, snapshot_ids: list[int]) -> dict[int, int]:
        """Filas escritas hasta ahora por las ejecuciones en curso."""
        if not snapshot_ids:
            return {}
        values = self.redis.mget([progress_key(i) for i in snapshot_ids])
        return {i: int(v) for i, v in zip(snapshot_ids, values, strict=True) if v is not None}

    def _on_batch(self, query_id: int, enqueued_ms: int, snapshot: DatasetSnapshot) -> OnBatch:
        def on_batch(rows: int) -> None:
            self.redis.set(progress_key(snapshot.id), rows, ex=PROGRESS_TTL_SECONDS)
            by = self.cancelled_by(query_id, enqueued_ms)
            if by is not None:
                raise RunCancelledError(f"Cancelada por {by}")

        return on_batch

    # --- Actor ------------------------------------------------------------------------------------

    def _retry_limit(self, message: dramatiq.Message[Any] | None) -> int:
        limit = message.options.get("max_retries") if message else None
        return self.settings.worker.max_retries if limit is None else int(limit)

    def _should_retry(self, retries: int, exc: BaseException) -> bool:
        limit = self._retry_limit(CurrentMessage.get_current_message())
        # ``retries``: reintentos ya hechos antes de este fallo (0 en el primero).
        retryable = isinstance(exc, SourceFailedError) or (
            isinstance(exc, DeliveryError) and exc.retry
        )
        return retryable and retries < limit

    def _run_query(
        self, query_id: int, snapshot_id: int | None, values: dict[str, Any] | None = None
    ) -> None:
        message = CurrentMessage.get_current_message()
        attempt = 1 + int(message.options.get("retries", 0)) if message else 1
        ctx = self.context
        with ctx.session() as db:
            query = db.get(SavedQuery, query_id)
            snapshot = db.get(DatasetSnapshot, snapshot_id) if snapshot_id else None
            if query is None:
                log.info("consulta_borrada", consulta=query_id)
                return
            enqueued_ms = message.message_timestamp if message else int(time.time() * 1000)
            if snapshot is not None and snapshot.status == SnapshotStatus.CANCELLED:
                return
            cancelled = self.cancelled_by(query_id, enqueued_ms)
            if cancelled is not None:
                if snapshot is not None and snapshot.status == SnapshotStatus.QUEUED:
                    self._fail(db, snapshot, f"Cancelada por {cancelled}", SnapshotStatus.CANCELLED)
                log.info("ejecucion_cancelada", consulta=query_id, por=cancelled)
                return
            # En un reintento, el intento anterior ya quedó en el historial: se crea otro snapshot
            # con el mismo origen.
            trigger = snapshot.trigger_type if snapshot else "schedule"
            triggered_by = snapshot.triggered_by if snapshot else None
            if snapshot is not None and snapshot.status != SnapshotStatus.QUEUED:
                snapshot = None
            if values is None:
                schedule = db.query(QuerySchedule).filter_by(query_id=query.id).one_or_none()
                values = dict(schedule.param_values) if schedule else {}
            connection = query.connection
            if not connection.is_active:
                self._fail(db, snapshot, "La conexión está desactivada")
                return
            cfg = self.settings.connections
            limiter = ConcurrentRateLimiter(
                self.limiter_backend,
                f"cm:conexion:{connection.id}",
                limit=connection.max_concurrency or cfg.pool_max_size,
                ttl=((connection.query_timeout_seconds or cfg.query_timeout_seconds) + 120) * 1000,
            )
            with limiter.acquire(raise_on_failure=False) as acquired:
                if not acquired:
                    self._requeue(query_id, snapshot_id, values, message)
                    return
                pool = pool_for(ctx.pools, ctx.box, connection, cfg)
                if snapshot is None:
                    snapshot = new_snapshot(dataset_for_query(db, query), trigger, triggered_by)
                    db.add(snapshot)
                    db.flush()
                result = materialize(
                    db,
                    ctx.storage,
                    pool,
                    query,
                    values,
                    limits=query_limits(connection, cfg),
                    settings=self.settings.datasets,
                    snapshot=snapshot,
                    attempt=attempt,
                    on_batch=self._on_batch(query_id, enqueued_ms, snapshot),
                    timezone=self.settings.worker.timezone,
                )
                self.redis.delete(progress_key(snapshot.id))
            self._audit_execution(db, query, result)
            scheduled = result.trigger_type == "schedule"
            if result.status == SnapshotStatus.FAILED:
                retries = int(message.options.get("retries", 0)) if message else 0
                if scheduled and retries >= self._retry_limit(message):
                    notify_failure(db, self.settings, query, result.error or "Error en la fuente")
                raise SourceFailedError(result.error or "Error en la fuente")
            if scheduled and result.status == SnapshotStatus.SUCCESS:
                run_ids = queue_runs(db, result, query.id)
                db.commit()
                self.enqueue_deliveries(run_ids)

    def _deliver(self, run_id: int) -> None:
        message = CurrentMessage.get_current_message()
        retries = int(message.options.get("retries", 0)) if message else 0
        ctx = self.context
        with ctx.session() as db:
            try:
                run_delivery(
                    db,
                    ctx.storage,
                    self.settings,
                    ctx.box,
                    run_id,
                    attempt=retries + 1,
                    final=retries >= self._retry_limit(message),
                )
            finally:
                if links.purge_expired(db, ctx.storage):
                    db.commit()

    def _export_dataset(self, export_id: int) -> None:
        with self.context.session() as db:
            export = db.get(DatasetExport, export_id)
            if export is None or export.status != SnapshotStatus.QUEUED:
                return
            run_export(db, self.context.storage, export, self.settings.datasets)

    def _requeue(
        self,
        query_id: int,
        snapshot_id: int | None,
        values: dict[str, Any] | None,
        message: dramatiq.Message[Any] | None,
    ) -> None:
        log.info("conexion_ocupada", consulta=query_id)
        options = dict(message.options) if message else {}
        self.run_query.send_with_options(
            args=(query_id, snapshot_id),
            kwargs={"values": values},
            delay=self.settings.worker.busy_retry_seconds * 1000,
            max_retries=options.get("max_retries", self.settings.worker.max_retries),
        )

    @staticmethod
    def _audit_execution(db: Session, query: SavedQuery, snapshot: DatasetSnapshot) -> None:
        """Deja la ejecución en la auditoría (para el uso de la aplicación: tiempos y errores)."""
        ok = snapshot.status == SnapshotStatus.SUCCESS
        event = record(
            db,
            AuditAction.QUERY_EXECUTE,
            AuditContext(),
            username=snapshot.triggered_by,
            result=AuditResult.SUCCESS if ok else AuditResult.FAILURE,
            object_type=AuditObjectType.QUERY,
            object_id=query.id,
            object_name=query.name,
            detail={
                "dataset_id": snapshot.dataset_id,
                "snapshot_id": snapshot.id,
                "trigger": snapshot.trigger_type,
                "attempt": snapshot.attempt,
                "rows": snapshot.row_count,
                "truncated": snapshot.truncated,
                "error": snapshot.error,
            },
        )
        event.duration_ms = snapshot.duration_ms
        db.commit()

    @staticmethod
    def _fail(
        db: Session,
        snapshot: DatasetSnapshot | None,
        error: str,
        status: SnapshotStatus = SnapshotStatus.FAILED,
    ) -> None:
        if snapshot is not None:
            snapshot.status = status
            snapshot.error = error
            snapshot.finished_at = utcnow()
            db.commit()
        log.warning("ejecucion_no_realizada", motivo=error)

    def close(self) -> None:
        self.broker.close()
        self.context.close()
        self.redis.close()
