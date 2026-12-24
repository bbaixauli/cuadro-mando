"""Pool de conexiones por conexión configurada, con límite de concurrencia.

Cada conexión configurada tiene su pool: como mucho ``max_size`` conexiones a la vez contra la
fuente (protege la BBDD de origen). Quien no consigue sitio en ``acquire_timeout`` recibe
``ConnectionBusyError``. Las conexiones inactivas más de ``idle_seconds`` se cierran y las que han
fallado se descartan. Si cambian los parámetros (servidor, credencial…) el pool se sustituye.
"""

from __future__ import annotations

import contextlib
import hashlib
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http import HTTPStatus

import structlog

from cuadro_mando.api.errors import AppError
from cuadro_mando.connectors import ConnectionParams, DbApiConnection, connect

log = structlog.get_logger(__name__)


class ConnectionBusyError(AppError):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "connection_busy"

    def __init__(self, max_size: int) -> None:
        super().__init__(
            "La conexión está ocupada: ya hay demasiadas consultas en curso contra esta fuente. "
            "Inténtalo de nuevo en unos minutos.",
            detail={"max_concurrency": max_size},
        )


def fingerprint(params: ConnectionParams) -> str:
    """Huella de los parámetros (incluida la contraseña) para detectar cambios."""
    return hashlib.sha256(f"{params!r}|{params.password}|{params.ca_cert}".encode()).hexdigest()


@dataclass
class _Idle:
    conn: DbApiConnection
    since: float


class ConnectionPool:
    def __init__(
        self,
        params: ConnectionParams,
        *,
        max_size: int,
        acquire_timeout: float,
        idle_seconds: float,
        connector: Callable[[ConnectionParams], DbApiConnection] = connect,
    ) -> None:
        self.params = params
        self.max_size = max_size
        self.acquire_timeout = acquire_timeout
        self.idle_seconds = idle_seconds
        self.fingerprint = fingerprint(params)
        self._connector = connector
        self._slots = threading.BoundedSemaphore(max_size)
        self._idle: list[_Idle] = []
        self._lock = threading.Lock()
        self._closed = False
        self.in_use = 0

    def _take_idle(self) -> DbApiConnection | None:
        now = time.monotonic()
        with self._lock:
            while self._idle:
                item = self._idle.pop()  # la más reciente: más probable que siga viva
                if now - item.since <= self.idle_seconds:
                    return item.conn
                _close_quietly(item.conn)
        return None

    def _give_back(self, conn: DbApiConnection) -> None:
        try:
            rollback = getattr(conn, "rollback", None)
            if rollback is not None:
                rollback()  # sin transacciones abiertas al volver al pool
        except Exception:
            _close_quietly(conn)
            return
        with self._lock:
            if self._closed:
                _close_quietly(conn)
            else:
                self._idle.append(_Idle(conn, time.monotonic()))

    @contextmanager
    def connection(self) -> Iterator[DbApiConnection]:
        """Conexión del pool; se descarta si el bloque termina con una excepción."""
        if not self._slots.acquire(timeout=self.acquire_timeout):
            raise ConnectionBusyError(self.max_size)
        with self._lock:
            self.in_use += 1
        try:
            conn = self._take_idle() or self._connector(self.params)
            try:
                yield conn
            except BaseException:
                _close_quietly(conn)
                raise
            self._give_back(conn)
        finally:
            with self._lock:
                self.in_use -= 1
            self._slots.release()

    @property
    def idle(self) -> int:
        return len(self._idle)

    def close(self) -> None:
        """Cierra las conexiones libres; las que están en uso se cierran al devolverse."""
        with self._lock:
            self._closed = True
            idle, self._idle = self._idle, []
        for item in idle:
            _close_quietly(item.conn)


def _close_quietly(conn: DbApiConnection) -> None:
    with contextlib.suppress(Exception):
        conn.close()


class PoolRegistry:
    """Pools por id de conexión configurada."""

    def __init__(
        self,
        *,
        acquire_timeout: float,
        idle_seconds: float,
        connector: Callable[[ConnectionParams], DbApiConnection] = connect,
    ) -> None:
        self.acquire_timeout = acquire_timeout
        self.idle_seconds = idle_seconds
        self._connector = connector
        self._pools: dict[int, ConnectionPool] = {}
        self._lock = threading.Lock()

    def pool(self, connection_id: int, params: ConnectionParams, max_size: int) -> ConnectionPool:
        print_ = fingerprint(params)
        with self._lock:
            current = self._pools.get(connection_id)
            if current and current.fingerprint == print_ and current.max_size == max_size:
                return current
            if current:
                log.info("pool_sustituido", connection_id=connection_id)
                current.close()
            pool = ConnectionPool(
                params,
                max_size=max_size,
                acquire_timeout=self.acquire_timeout,
                idle_seconds=self.idle_seconds,
                connector=self._connector,
            )
            self._pools[connection_id] = pool
            return pool

    def set_acquire_timeout(self, seconds: float) -> None:
        """Cambia la espera por una conexión libre, también en los pools ya abiertos."""
        with self._lock:
            self.acquire_timeout = seconds
            for pool in self._pools.values():
                pool.acquire_timeout = seconds

    def discard(self, connection_id: int) -> None:
        with self._lock:
            pool = self._pools.pop(connection_id, None)
        if pool:
            pool.close()

    def close_all(self) -> None:
        with self._lock:
            pools, self._pools = list(self._pools.values()), {}
        for pool in pools:
            pool.close()
