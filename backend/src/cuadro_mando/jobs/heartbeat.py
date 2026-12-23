"""Latido de workers y planificador en Redis, para verlos desde la API (estado del sistema).

Cada proceso guarda ``cuadro-mando:heartbeat:<proceso>:<instancia>`` con caducidad: si deja de
latir, la clave desaparece sola. (El healthcheck del contenedor usa además un fichero local.)
"""

from __future__ import annotations

import os
import socket
import time
from dataclasses import dataclass

import redis
import structlog

log = structlog.get_logger(__name__)

PREFIX = "cuadro-mando:heartbeat"
TTL_SECONDS = 60


def instance_name() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def beat(client: redis.Redis, process: str, instance: str) -> None:
    """Renueva el latido; un fallo de Redis no debe parar el proceso."""
    try:
        client.set(f"{PREFIX}:{process}:{instance}", str(time.time()), ex=TTL_SECONDS)
    except redis.RedisError as exc:
        log.warning("latido_no_guardado", proceso=process, error=str(exc))


@dataclass(frozen=True, slots=True)
class Alive:
    instance: str
    age_seconds: float


def alive(client: redis.Redis, process: str) -> list[Alive]:
    """Instancias de ``process`` con un latido reciente."""
    found = []
    now = time.time()
    for key in client.scan_iter(match=f"{PREFIX}:{process}:*", count=100):
        value = client.get(key)
        name = (key.decode() if isinstance(key, bytes) else str(key)).split(":", 3)[-1]
        try:
            age = now - float(value.decode() if isinstance(value, bytes) else str(value))
        except (TypeError, ValueError):
            continue
        found.append(Alive(name, max(age, 0)))
    return sorted(found, key=lambda a: a.instance)
