from __future__ import annotations

import threading
import time
from dataclasses import replace

import pytest

from cuadro_mando.connectors import ConnectionParams
from cuadro_mando.connectors.pool import ConnectionBusyError, ConnectionPool, PoolRegistry
from cuadro_mando.db.models import ServerEngine

PARAMS = ConnectionParams(
    engine=ServerEngine.POSTGRESQL,
    host="db",
    port=5432,
    database="x",
    username="u",
    password="p",
)


class FakeConnection:
    def __init__(self) -> None:
        self.closed = False
        self.rollbacks = 0

    def cursor(self) -> None:
        return None

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


class Connector:
    def __init__(self) -> None:
        self.created: list[FakeConnection] = []

    def __call__(self, params: ConnectionParams) -> FakeConnection:
        conn = FakeConnection()
        self.created.append(conn)
        return conn


def _pool(connector: Connector, **kwargs: float) -> ConnectionPool:
    options = {"max_size": 2, "acquire_timeout": 0.05, "idle_seconds": 60} | kwargs
    return ConnectionPool(PARAMS, connector=connector, **options)  # type: ignore[arg-type]


def test_reutiliza_las_conexiones_libres() -> None:
    connector = Connector()
    pool = _pool(connector)

    with pool.connection() as primera:
        assert isinstance(primera, FakeConnection)
    with pool.connection() as segunda:
        pass

    assert primera is segunda
    assert len(connector.created) == 1
    assert primera.rollbacks == 2  # sin transacciones abiertas al volver
    assert pool.idle == 1


def test_limite_de_concurrencia() -> None:
    connector = Connector()
    pool = _pool(connector, max_size=1)

    with pool.connection(), pytest.raises(ConnectionBusyError) as error, pool.connection():
        pass

    assert error.value.detail == {"max_concurrency": 1}
    with pool.connection():  # el hueco se libera al salir
        assert pool.in_use == 1


def test_espera_a_que_se_libere_un_hueco() -> None:
    connector = Connector()
    pool = _pool(connector, max_size=1, acquire_timeout=2)
    ocupada = threading.Event()

    def ocupar() -> None:
        with pool.connection():
            ocupada.set()
            time.sleep(0.2)

    hilo = threading.Thread(target=ocupar)
    hilo.start()
    ocupada.wait()
    with pool.connection():
        pass
    hilo.join()

    assert len(connector.created) == 1


def test_descarta_la_conexion_si_falla() -> None:
    connector = Connector()
    pool = _pool(connector)

    def fallar() -> None:
        with pool.connection():
            raise RuntimeError("se cayó")

    with pytest.raises(RuntimeError):
        fallar()

    assert connector.created[0].closed
    assert pool.idle == 0
    assert pool.in_use == 0


def test_cierra_las_conexiones_inactivas_demasiado_tiempo() -> None:
    connector = Connector()
    pool = _pool(connector, idle_seconds=0)

    with pool.connection() as primera:
        assert isinstance(primera, FakeConnection)
    time.sleep(0.01)
    with pool.connection() as segunda:
        pass

    assert primera is not segunda
    assert primera.closed


def test_registro_sustituye_el_pool_si_cambian_los_parametros() -> None:
    connector = Connector()
    registry = PoolRegistry(acquire_timeout=0.05, idle_seconds=60, connector=connector)

    pool = registry.pool(1, PARAMS, 2)
    with pool.connection() as conn:
        assert isinstance(conn, FakeConnection)

    assert registry.pool(1, PARAMS, 2) is pool
    nuevo = registry.pool(1, replace(PARAMS, password="otra"), 2)
    assert nuevo is not pool
    assert conn.closed  # se cerraron las libres del pool anterior
    assert registry.pool(1, replace(PARAMS, password="otra"), 3) is not nuevo

    registry.close_all()
    assert registry.pool(1, PARAMS, 2) is not pool


def test_la_conexion_en_uso_se_cierra_al_devolverla_a_un_pool_sustituido() -> None:
    connector = Connector()
    registry = PoolRegistry(acquire_timeout=0.05, idle_seconds=60, connector=connector)
    pool = registry.pool(1, PARAMS, 2)

    with pool.connection() as conn:
        assert isinstance(conn, FakeConnection)
        registry.discard(1)

    assert conn.closed
