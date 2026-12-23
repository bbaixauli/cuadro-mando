"""Procesos ``cuadro-mando-worker`` y ``cuadro-mando-scheduler``.

Ambos escriben un latido (``/tmp/cuadro-mando-<proceso>.heartbeat``) que comprueba el
healthcheck del contenedor: ``python -m cuadro_mando.healthcheck --heartbeat <fichero>``.
"""

from __future__ import annotations

import signal
import tempfile
import threading
from pathlib import Path
from types import FrameType

import structlog
from dramatiq import Worker

from cuadro_mando.config import get_settings
from cuadro_mando.jobs import heartbeat
from cuadro_mando.jobs.scheduler import Scheduler
from cuadro_mando.jobs.tasks import Jobs
from cuadro_mando.logging_config import configure_logging

log = structlog.get_logger(__name__)


def heartbeat_file(process: str) -> Path:
    return Path(tempfile.gettempdir()) / f"cuadro-mando-{process}.heartbeat"


def _beat(path: Path) -> None:
    path.touch()


def _on_signals(stop: threading.Event) -> None:
    def handler(signum: int, _frame: FrameType | None) -> None:
        log.info("parando", senal=signal.Signals(signum).name)
        stop.set()

    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)


def worker() -> None:
    settings = get_settings()
    configure_logging(settings)
    jobs = Jobs(settings)
    stop = threading.Event()
    _on_signals(stop)
    w = Worker(jobs.broker, queues={settings.worker.queue}, worker_threads=settings.worker.threads)
    w.start()
    log.info("worker", cola=settings.worker.queue, hilos=settings.worker.threads)
    beat = heartbeat_file("worker")
    instance = heartbeat.instance_name()

    def pulse() -> None:
        _beat(beat)
        heartbeat.beat(jobs.redis, "worker", instance)

    try:
        pulse()
        while not stop.wait(10):
            pulse()
        _beat(beat)
    finally:
        w.stop(timeout=30_000)
        jobs.close()


def scheduler() -> None:
    settings = get_settings()
    configure_logging(settings)
    jobs = Jobs(settings)
    service = Scheduler(jobs)
    stop = threading.Event()
    _on_signals(stop)
    beat = heartbeat_file("scheduler")

    def pulse() -> None:
        _beat(beat)
        heartbeat.beat(jobs.redis, "scheduler", service.instance)

    thread = threading.Thread(target=service.loop, kwargs={"heartbeat": pulse})
    thread.start()
    log.info("planificador", instancia=service.instance)
    try:
        stop.wait()
    finally:
        service.stop()
        thread.join(timeout=30)
        jobs.close()
