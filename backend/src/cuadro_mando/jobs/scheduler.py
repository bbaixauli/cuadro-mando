"""Planificador: lanza las consultas según su cron (APScheduler, una sola instancia activa).

Puede haber varias réplicas del proceso: solo la que tiene el cerrojo de Redis planifica, y lo
renueva periódicamente; si lo pierde, deja de planificar hasta recuperarlo. Las planificaciones se
leen de la BBDD cada ``CM_WORKER__SYNC_SECONDS`` y cada disparo crea un snapshot «en cola» y
encola su ejecución para los workers.
"""

from __future__ import annotations

import datetime as dt
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

import structlog
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select, true

from cuadro_mando.audit import purge
from cuadro_mando.datasets.snapshots import queue_snapshot
from cuadro_mando.datasets.system import refresh_audit_dataset
from cuadro_mando.db.models import QuerySchedule, SavedQuery
from cuadro_mando.db.types import utcnow
from cuadro_mando.deliveries import links
from cuadro_mando.jobs.tasks import Jobs

log = structlog.get_logger(__name__)

LOCK_KEY = "cm:planificador"


def _text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value


def cron_trigger(cron: str, timezone: str) -> CronTrigger:
    """Valida y construye el disparador (cinco campos: minuto hora día mes día-de-la-semana)."""
    return CronTrigger.from_crontab(cron, timezone=timezone)


def next_run(cron: str, timezone: str, after: dt.datetime | None = None) -> dt.datetime | None:
    now = after or dt.datetime.now(dt.UTC)
    fire = cron_trigger(cron, timezone).get_next_fire_time(None, now)
    return fire.astimezone(dt.UTC) if fire else None


@dataclass
class Scheduler:
    jobs: Jobs
    instance: str = field(default_factory=lambda: uuid.uuid4().hex)
    _scheduler: BackgroundScheduler | None = None
    _signatures: dict[int, tuple[str, str]] = field(default_factory=dict)
    _stop: threading.Event = field(default_factory=threading.Event)
    _system_signature: tuple[bool, str, str, str] | None = None

    # --- Cerrojo ----------------------------------------------------------------------------------

    def acquire_lock(self) -> bool:
        """Toma o renueva el cerrojo; ``False`` si lo tiene otra instancia."""
        ttl = self.jobs.settings.worker.lock_seconds
        r = self.jobs.redis
        if r.set(LOCK_KEY, self.instance, nx=True, ex=ttl):
            return True
        holder = r.get(LOCK_KEY)
        if holder is not None and _text(holder) == self.instance:
            r.expire(LOCK_KEY, ttl)
            return True
        return False

    def release_lock(self) -> None:
        r = self.jobs.redis
        holder = r.get(LOCK_KEY)
        if holder is not None and _text(holder) == self.instance:
            r.delete(LOCK_KEY)

    # --- Planificación ----------------------------------------------------------------------------

    def fire(self, query_id: int) -> None:
        """Disparo de una planificación: snapshot «en cola» y mensaje para los workers."""
        with self.jobs.context.session() as db:
            schedule = db.scalar(select(QuerySchedule).where(QuerySchedule.query_id == query_id))
            query = db.get(SavedQuery, query_id)
            if schedule is None or query is None or not schedule.enabled:
                return
            snapshot = queue_snapshot(db, query, "schedule", None)
            schedule.last_enqueued_at = utcnow()
            db.commit()
            self.jobs.enqueue(query.id, snapshot.id, max_retries=schedule.max_retries)
            log.info("consulta_planificada", consulta=query.name, snapshot=snapshot.id)

    def sync(self) -> int:
        """Ajusta los trabajos a las planificaciones activas y devuelve cuántas hay."""
        assert self._scheduler is not None  # noqa: S101
        with self.jobs.context.session() as db:
            wanted = {
                s.query_id: (s.cron, s.timezone)
                for s in db.scalars(select(QuerySchedule).where(QuerySchedule.enabled == true()))
            }
        for query_id in set(self._signatures) - set(wanted):
            self._scheduler.remove_job(f"consulta-{query_id}")
            del self._signatures[query_id]
        for query_id, signature in wanted.items():
            if self._signatures.get(query_id) == signature:
                continue
            try:
                trigger = cron_trigger(*signature)
            except ValueError as exc:
                log.warning("planificacion_no_valida", consulta=query_id, error=str(exc))
                continue
            self._scheduler.add_job(
                self.fire,
                trigger,
                args=(query_id,),
                id=f"consulta-{query_id}",
                replace_existing=True,
                coalesce=True,
                max_instances=1,
                misfire_grace_time=60,
            )
            self._signatures[query_id] = signature
        return len(wanted)

    def purge_audit(self) -> int:
        """Purga los eventos de auditoría más antiguos que la retención configurada."""
        days = self.jobs.settings.audit.retention_days
        with self.jobs.context.session() as db:
            deleted = purge(db, days)
            db.commit()
        log.info("auditoria_purgada", eventos=deleted, retencion_dias=days)
        return deleted

    def refresh_usage(self) -> None:
        """Regenera el dataset de auditoría (cuadro de uso de la aplicación)."""
        settings = self.jobs.settings
        with self.jobs.context.session() as db:
            refresh_audit_dataset(
                db, self.jobs.context.storage, settings.audit.dataset_days, settings.worker.timezone
            )
            db.commit()

    def purge_links(self) -> int:
        """Borra los ficheros de los enlaces públicos caducados de los envíos (#100)."""
        with self.jobs.context.session() as db:
            purged = links.purge_expired(db, self.jobs.context.storage)
            db.commit()
        if purged:
            log.info("enlaces_caducados_borrados", enlaces=purged)
        return purged

    def plan_system_jobs(self) -> None:
        """Purga de la auditoría y dataset de uso, según la configuración actual.

        Se llama en cada vuelta del bucle: si la administración cambia la retención, los cron o
        la zona horaria, se vuelven a planificar sin reiniciar (#98).
        """
        assert self._scheduler is not None  # noqa: S101
        settings = self.jobs.settings
        audit, timezone = settings.audit, settings.worker.timezone
        signature = (audit.retention_days > 0, audit.purge_cron, audit.dataset_cron, timezone)
        if signature == self._system_signature:
            return
        first = self._system_signature is None
        self._system_signature = signature
        for job_id in ("purga-auditoria", "dataset-uso"):
            if self._scheduler.get_job(job_id) is not None:
                self._scheduler.remove_job(job_id)
        try:
            if audit.retention_days > 0:
                # Solo corre en la instancia activa: las demás tienen el planificador en pausa.
                self._scheduler.add_job(
                    self.purge_audit,
                    cron_trigger(audit.purge_cron, timezone),
                    id="purga-auditoria",
                    coalesce=True,
                    max_instances=1,
                    misfire_grace_time=3600,
                )
            extra = {"next_run_time": dt.datetime.now(dt.UTC)} if first else {}
            self._scheduler.add_job(
                self.refresh_usage,
                cron_trigger(audit.dataset_cron, timezone),
                id="dataset-uso",
                coalesce=True,
                max_instances=1,
                misfire_grace_time=600,
                **extra,  # también al arrancar
            )
        except ValueError as exc:
            log.warning("planificacion_sistema_no_valida", error=str(exc))
        if not first:
            log.info(
                "planificacion_sistema_cambiada", purga=audit.purge_cron, uso=audit.dataset_cron
            )

    def start(self) -> None:
        self._scheduler = BackgroundScheduler(timezone=self.jobs.settings.worker.timezone)
        self.plan_system_jobs()
        self._scheduler.add_job(
            self.purge_links,
            IntervalTrigger(hours=1),
            id="purga-enlaces",
            coalesce=True,
            max_instances=1,
        )
        self._scheduler.start(paused=True)

    def stop(self) -> None:
        self._stop.set()
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
        self.release_lock()

    def loop(self, heartbeat: Callable[[], None] | None = None) -> None:
        """Bucle principal: cerrojo, sincronización y pausa/reanudación según el liderazgo."""
        self.start()
        assert self._scheduler is not None  # noqa: S101
        leader = False
        interval = min(
            self.jobs.settings.worker.sync_seconds, self.jobs.settings.worker.lock_seconds // 3
        )
        while not self._stop.is_set():
            try:
                now_leader = self.acquire_lock()
                self.plan_system_jobs()
                if now_leader:
                    count = self.sync()
                    if not leader:
                        self._scheduler.resume()
                        log.info("planificador_activo", instancia=self.instance, consultas=count)
                elif leader:
                    self._scheduler.pause()
                    log.warning("planificador_en_espera", instancia=self.instance)
                leader = now_leader
                if heartbeat:
                    heartbeat()
            except Exception:
                log.exception("planificador_error")
            self._stop.wait(interval)
