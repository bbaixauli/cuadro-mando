"""Caché en Redis de la introspección de las fuentes (esquemas, tablas y columnas)."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from typing import Any

import redis
import structlog

from cuadro_mando.db.types import utcnow

log = structlog.get_logger(__name__)

PREFIX = "cm:schema:"


class SchemaCache:
    """Guarda resultados JSON con caducidad. Si Redis falla, se consulta la fuente sin caché."""

    def __init__(self, client: redis.Redis, ttl_seconds: int) -> None:
        self.client = client
        self.ttl_seconds = ttl_seconds

    def get_or_load(
        self, key: str, loader: Callable[[], Any], *, refresh: bool = False
    ) -> tuple[Any, dt.datetime]:
        """Valor de la caché (o recién cargado) y cuándo se obtuvo de la fuente."""
        full_key = PREFIX + key
        if not refresh:
            try:
                raw = self.client.get(full_key)
            except redis.RedisError as exc:
                log.warning("cache_esquema_no_disponible", error=str(exc))
                raw = None
            if raw is not None:
                stored = json.loads(raw)
                return stored["data"], dt.datetime.fromisoformat(stored["cached_at"])
        data = loader()
        now = utcnow()
        try:
            payload = json.dumps({"data": data, "cached_at": now.isoformat()})
            self.client.set(full_key, payload, ex=self.ttl_seconds)
        except redis.RedisError as exc:
            log.warning("cache_esquema_no_disponible", error=str(exc))
        return data, now

    def invalidate(self, connection_id: int) -> None:
        """Borra todo lo guardado de una conexión."""
        try:
            keys = list(self.client.scan_iter(f"{PREFIX}{connection_id}:*"))
            if keys:
                self.client.delete(*keys)
        except redis.RedisError as exc:
            log.warning("cache_esquema_no_disponible", error=str(exc))
