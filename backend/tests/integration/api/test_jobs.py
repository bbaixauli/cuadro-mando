"""Planificador → Redis → worker → snapshot, con la BBDD fuente y Redis en contenedores."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from dramatiq import Worker
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.config import Settings, WorkerSettings
from cuadro_mando.db.models import AuditEvent, Dataset, DatasetSnapshot, SnapshotStatus
from cuadro_mando.jobs.scheduler import Scheduler
from cuadro_mando.jobs.tasks import Jobs
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_connections import _connection
from tests.integration.connectors.test_query import _params, _run
from tests.support.containers import DbParams

AddUser = Callable[..., int]
AddRole = Callable[..., int]

SQL = "SELECT n, n * 2 AS doble FROM jobs_src.numeros WHERE n <= :hasta"


@pytest.fixture
def settings(settings: Settings) -> Settings:
    """Cola propia por prueba y esperas cortas para los reintentos."""
    worker = WorkerSettings(
        queue=f"pruebas-{uuid.uuid4().hex[:8]}",
        min_backoff_seconds=1,
        max_backoff_seconds=1,
        busy_retry_seconds=1,
        max_retries=1,
        threads=2,
    )
    # Lotes pequeños: el progreso y la cancelación se comprueban tras cada lote.
    connections = settings.connections.model_copy(update={"fetch_batch_size": 100})
    return settings.model_copy(update={"worker": worker, "connections": connections})


@pytest.fixture
def fuente(postgres_db: DbParams) -> Iterator[DbParams]:
    params = _params(postgres_db)
    _run(
        params,
        "DROP SCHEMA IF EXISTS jobs_src CASCADE",
        "CREATE SCHEMA jobs_src",
        "CREATE TABLE jobs_src.numeros AS SELECT generate_series(1, 50) AS n",
    )
    yield postgres_db
    _run(params, "DROP SCHEMA jobs_src CASCADE")


@pytest.fixture
def jobs(settings: Settings) -> Iterator[Jobs]:
    """``Jobs`` de un worker (con su propio contexto: BBDD, almacenamiento y pools)."""
    j = Jobs(settings)
    yield j
    j.close()


@pytest.fixture
def worker(jobs: Jobs, settings: Settings) -> Iterator[Worker]:
    w = Worker(jobs.broker, queues={settings.worker.queue}, worker_threads=2, worker_timeout=100)
    w.start()
    yield w
    w.stop(timeout=10_000)


@pytest.fixture
def autor(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    usuario = add_user("autor")
    add_role("Autores", ["queries.create", "connections.manage"], users=[usuario])
    login(client, "autor", USER_PASSWORD)
    return client


def _query(client: TestClient, db: DbParams, sql: str = SQL, **conexion: Any) -> dict[str, Any]:
    conn = _connection(client, db, **conexion)
    respuesta = client.post(
        "/api/v1/queries",
        json={
            "name": f"Números {uuid.uuid4().hex[:6]}",
            "connection_id": conn["id"],
            "sql": sql,
            "parameters": [{"name": "hasta", "type": "integer", "default": 10}],
        },
    )
    assert respuesta.status_code == 201, respuesta.text
    datos: dict[str, Any] = respuesta.json()
    return datos


def _wait(
    engine: Engine,
    query_id: int,
    done: Callable[[list[DatasetSnapshot]], bool],
    timeout: float = 30,
) -> list[DatasetSnapshot]:
    deadline = time.monotonic() + timeout
    while True:
        with Session(engine) as db:
            snapshots = list(
                db.scalars(
                    select(DatasetSnapshot)
                    .join(Dataset, Dataset.id == DatasetSnapshot.dataset_id)
                    .where(Dataset.query_id == query_id)
                    .order_by(DatasetSnapshot.id)
                )
            )
        if done(snapshots):
            return snapshots
        if time.monotonic() > deadline:
            pytest.fail(f"Tiempo agotado; snapshots: {[(s.status, s.error) for s in snapshots]}")
        time.sleep(0.3)


def _finished(snapshots: list[DatasetSnapshot], count: int = 1) -> bool:
    terminal = {SnapshotStatus.SUCCESS, SnapshotStatus.FAILED, SnapshotStatus.CANCELLED}
    return len([s for s in snapshots if s.status in terminal]) >= count


def test_planificacion_y_disparo_hasta_el_snapshot(
    autor: TestClient, fuente: DbParams, jobs: Jobs, worker: Worker, migrated_engine: Engine
) -> None:
    consulta = _query(autor, fuente)
    qid = consulta["id"]

    mala = autor.put(f"/api/v1/queries/{qid}/schedule", json={"cron": "60 * * * *"})
    assert mala.status_code == 422
    assert mala.json()["error"]["code"] == "invalid_schedule"
    sin_valor = autor.put(
        f"/api/v1/queries/{qid}/schedule", json={"cron": "0 6 * * *", "values": {"hasta": "x"}}
    )
    assert sin_valor.status_code == 422

    plan = autor.put(
        f"/api/v1/queries/{qid}/schedule",
        json={"cron": "0  6 * * 1-5", "values": {"hasta": 5}, "timezone": "Europe/Madrid"},
    )
    assert plan.status_code == 200, plan.text
    assert plan.json()["cron"] == "0 6 * * 1-5"
    assert plan.json()["next_run_at"] is not None
    assert autor.get(f"/api/v1/queries/{qid}/schedule").json()["values"] == {"hasta": 5}

    scheduler = Scheduler(jobs)
    scheduler.start()
    try:
        assert scheduler.sync() >= 1
        job = scheduler._scheduler.get_job(f"consulta-{qid}")  # type: ignore[union-attr]
        assert job is not None
        # En vez de esperar al cron, se dispara como lo haría APScheduler.
        scheduler.fire(qid)
    finally:
        scheduler.stop()

    snapshots = _wait(migrated_engine, qid, _finished)
    assert snapshots[0].status == SnapshotStatus.SUCCESS, snapshots[0].error
    assert snapshots[0].row_count == 5  # valores de la planificación
    assert snapshots[0].trigger_type == "schedule"

    # Al desactivarla, el planificador quita el trabajo.
    autor.put(f"/api/v1/queries/{qid}/schedule", json={"cron": "0 6 * * *", "enabled": False})
    scheduler = Scheduler(jobs)
    scheduler.start()
    try:
        scheduler.sync()
        assert scheduler._scheduler.get_job(f"consulta-{qid}") is None  # type: ignore[union-attr]
    finally:
        scheduler.stop()
    assert autor.delete(f"/api/v1/queries/{qid}/schedule").status_code == 204
    assert autor.get(f"/api/v1/queries/{qid}/schedule").json() is None


def test_ejecucion_manual_y_ejecucion_en_curso(
    app: FastAPI, autor: TestClient, fuente: DbParams, worker: Worker, migrated_engine: Engine
) -> None:
    consulta = _query(autor, fuente)
    qid = consulta["id"]

    respuesta = autor.post(f"/api/v1/queries/{qid}/run", json={"values": {"hasta": 20}})
    assert respuesta.status_code == 202, respuesta.text
    assert respuesta.json()["status"] == "queued"
    assert respuesta.json()["triggered_by"] == "autor"
    assert respuesta.json()["parameters"] == {"hasta": 20}

    snapshots = _wait(migrated_engine, qid, _finished)
    assert snapshots[0].status == SnapshotStatus.SUCCESS, snapshots[0].error
    assert snapshots[0].row_count == 20
    assert snapshots[0].id == respuesta.json()["id"]

    # La ejecución queda en la auditoría, con quién la pidió, su duración y sus filas.
    with Session(migrated_engine) as db:
        ejecucion = db.scalars(select(AuditEvent).where(AuditEvent.action == "query.execute")).one()
    assert (ejecucion.username, ejecucion.result, ejecucion.object_id) == (
        "autor",
        "success",
        str(qid),
    )
    assert ejecucion.duration_ms == snapshots[0].duration_ms
    assert ejecucion.detail is not None
    assert ejecucion.detail["rows"] == 20
    assert ejecucion.detail["trigger"] == "manual"

    # Sin worker que la recoja, la siguiente queda en cola y no se admite otra.
    worker.stop(timeout=10_000)
    assert autor.post(f"/api/v1/queries/{qid}/run").status_code == 202
    otra = autor.post(f"/api/v1/queries/{qid}/run")
    assert otra.status_code == 409
    assert otra.json()["error"]["code"] == "already_running"

    historial = autor.get(f"/api/v1/queries/{qid}/runs").json()
    assert [r["status"] for r in historial] == ["queued", "success"]
    # La que está en cola ya muestra sus valores (aquí, los de por defecto).
    assert historial[0]["parameters"] == {"hasta": 10}
    assert historial[1]["parameters"] == {"hasta": 20}
    assert historial[1]["row_count"] == 20


def test_reintentos_con_espera(
    autor: TestClient, fuente: DbParams, worker: Worker, migrated_engine: Engine
) -> None:
    consulta = _query(autor, fuente, sql="SELECT * FROM jobs_src.no_existe WHERE 1 = :hasta")
    qid = consulta["id"]
    autor.put(
        f"/api/v1/queries/{qid}/schedule",
        json={"cron": "0 6 * * *", "max_retries": 1, "enabled": False},
    )

    assert autor.post(f"/api/v1/queries/{qid}/run").status_code == 202

    snapshots = _wait(migrated_engine, qid, lambda s: _finished(s, 2))
    assert [(s.status, s.attempt) for s in snapshots] == [
        (SnapshotStatus.FAILED, 1),
        (SnapshotStatus.FAILED, 2),
    ]
    assert all("no_existe" in (s.error or "") for s in snapshots)
    time.sleep(2)  # no hay un tercer intento
    assert len(_wait(migrated_engine, qid, lambda _: True)) == 2


def test_concurrencia_maxima_por_conexion(
    autor: TestClient, fuente: DbParams, jobs: Jobs, worker: Worker, migrated_engine: Engine
) -> None:
    consulta = _query(autor, fuente, max_concurrency=1)
    qid = consulta["id"]
    from dramatiq.rate_limits import ConcurrentRateLimiter  # noqa: PLC0415

    # Otra ejecución ocupa la única plaza de la conexión (en cualquier worker).
    ocupada = ConcurrentRateLimiter(
        jobs.limiter_backend,
        f"cm:conexion:{consulta['connection']['id']}",
        limit=1,
        ttl=60_000,
    )
    with ocupada.acquire(raise_on_failure=False) as plaza:
        assert plaza
        assert autor.post(f"/api/v1/queries/{qid}/run").status_code == 202
        time.sleep(2.5)
        snapshots = _wait(migrated_engine, qid, lambda _: True)
        assert [s.status for s in snapshots] == [SnapshotStatus.QUEUED]

    snapshots = _wait(migrated_engine, qid, _finished)
    assert snapshots[0].status == SnapshotStatus.SUCCESS
    assert snapshots[0].attempt == 1  # esperar plaza no gasta reintentos


def test_una_sola_instancia_de_planificador(jobs: Jobs) -> None:
    a, b = Scheduler(jobs), Scheduler(jobs)
    try:
        assert a.acquire_lock()
        assert not b.acquire_lock()
        assert a.acquire_lock()  # renueva
        a.release_lock()
        assert b.acquire_lock()
    finally:
        a.release_lock()
        b.release_lock()


def test_permisos(
    autor: TestClient,
    fuente: DbParams,
    add_user: AddUser,
    add_role: AddRole,
    new_client: Callable[[], TestClient],
) -> None:
    consulta = _query(autor, fuente)
    qid = consulta["id"]
    lector_id = add_user("lector")
    lectores = add_role("Lectores", users=[lector_id])
    autor.put(f"/api/v1/sharing/query/{qid}/roles/{lectores}", json={"permissions": ["view"]})
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)

    assert lector.get(f"/api/v1/queries/{qid}/schedule").status_code == 200
    assert (
        lector.put(f"/api/v1/queries/{qid}/schedule", json={"cron": "0 6 * * *"}).status_code == 403
    )
    assert lector.post(f"/api/v1/queries/{qid}/run").status_code == 403
    assert lector.get(f"/api/v1/queries/{qid}/runs").json() == []


# --- Bajo demanda (#19) --------------------------------------------------------------------------

SLOW_SQL = (
    "SELECT n FROM generate_series(1, 100000) AS n WHERE n <= :hasta AND pg_sleep(0.002)::text = ''"
)


def _executor(
    autor: TestClient,
    qid: int,
    add_user: AddUser,
    add_role: AddRole,
    new_client: Callable[[], TestClient],
    *,
    username: str = "ejecutor",
) -> TestClient:
    usuario = add_user(username)
    rol = add_role(f"Ejecutores {username}", users=[usuario])
    autor.put(f"/api/v1/sharing/query/{qid}/roles/{rol}", json={"permissions": ["execute"]})
    cliente = new_client()
    login(cliente, username, USER_PASSWORD)
    return cliente


def _audit(engine: Engine, action: str) -> list[AuditEvent]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)
            )
        )


def test_bajo_demanda_desactivado_por_defecto_y_rate_limit(  # noqa: PLR0917
    autor: TestClient,
    fuente: DbParams,
    worker: Worker,
    migrated_engine: Engine,
    add_user: AddUser,
    add_role: AddRole,
    new_client: Callable[[], TestClient],
) -> None:
    consulta = _query(autor, fuente)
    qid = consulta["id"]
    assert (consulta["on_demand"], consulta["on_demand_interval"]) == (False, 300)
    ejecutor = _executor(autor, qid, add_user, add_role, new_client)

    negada = ejecutor.post(f"/api/v1/queries/{qid}/run")
    assert negada.status_code == 403
    assert negada.json()["error"]["code"] == "on_demand_disabled"
    # Solo quien edita la consulta la configura.
    assert ejecutor.patch(f"/api/v1/queries/{qid}", json={"on_demand": True}).status_code == 403

    cambio = autor.patch(
        f"/api/v1/queries/{qid}", json={"on_demand": True, "on_demand_interval": 60}
    )
    assert cambio.json()["on_demand"] is True
    lanzada = ejecutor.post(f"/api/v1/queries/{qid}/run", json={"values": {"hasta": 7}})
    assert lanzada.status_code == 202, lanzada.text
    assert (lanzada.json()["trigger"], lanzada.json()["triggered_by"]) == ("on_demand", "ejecutor")
    snapshots = _wait(migrated_engine, qid, _finished)
    assert (snapshots[0].status, snapshots[0].row_count) == (SnapshotStatus.SUCCESS, 7)

    limitada = ejecutor.post(f"/api/v1/queries/{qid}/run")
    assert limitada.status_code == 429
    assert limitada.json()["error"]["code"] == "rate_limited"
    assert 0 < int(limitada.headers["Retry-After"]) <= 60
    # Quien edita la consulta no tiene ese límite.
    assert autor.post(f"/api/v1/queries/{qid}/run").status_code == 202

    eventos = _audit(migrated_engine, "query.run")
    assert [(e.username, e.result, (e.detail or {}).get("mode")) for e in eventos] == [
        ("ejecutor", "success", "on_demand"),
        ("ejecutor", "failure", "on_demand"),
        ("autor", "success", "manual"),
    ]
    # Una ejecución terminada no se cancela.
    terminada = ejecutor.post(f"/api/v1/queries/{qid}/runs/{snapshots[0].id}/cancel")
    assert terminada.status_code == 409


def test_cancelar_una_ejecucion_en_cola(  # noqa: PLR0917
    autor: TestClient,
    fuente: DbParams,
    jobs: Jobs,
    settings: Settings,
    migrated_engine: Engine,
    add_user: AddUser,
    add_role: AddRole,
    new_client: Callable[[], TestClient],
) -> None:
    consulta = _query(autor, fuente)
    qid = consulta["id"]
    otro = _executor(autor, qid, add_user, add_role, new_client, username="otro")

    encolada = autor.post(f"/api/v1/queries/{qid}/run").json()
    # Quien no la lanzó ni edita la consulta no la cancela.
    assert otro.post(f"/api/v1/queries/{qid}/runs/{encolada['id']}/cancel").status_code == 403
    cancelada = autor.post(f"/api/v1/queries/{qid}/runs/{encolada['id']}/cancel")
    assert cancelada.status_code == 202, cancelada.text
    assert cancelada.json()["status"] == "cancelled"
    assert cancelada.json()["error"] == "Cancelada por autor"
    assert _audit(migrated_engine, "query.cancel")[0].username == "autor"

    # El worker descarta el mensaje y las ejecuciones posteriores no se ven afectadas. (La
    # cancelada, más antigua que el último snapshot correcto, la borra la retención.)
    nueva = autor.post(f"/api/v1/queries/{qid}/run")
    assert nueva.status_code == 202
    w = Worker(jobs.broker, queues={settings.worker.queue}, worker_threads=1, worker_timeout=100)
    w.start()
    try:
        _wait(migrated_engine, qid, lambda s: any(x.status == SnapshotStatus.SUCCESS for x in s))
        time.sleep(1)
    finally:
        w.stop(timeout=10_000)
    snapshots = _wait(migrated_engine, qid, lambda _: True)
    assert [(s.id, s.status) for s in snapshots] == [(nueva.json()["id"], SnapshotStatus.SUCCESS)]


def test_progreso_y_cancelacion_en_curso(
    autor: TestClient, fuente: DbParams, worker: Worker, migrated_engine: Engine
) -> None:
    consulta = _query(autor, fuente, sql=SLOW_SQL)
    qid = consulta["id"]
    lanzada = autor.post(f"/api/v1/queries/{qid}/run", json={"values": {"hasta": 100000}}).json()

    deadline = time.monotonic() + 30
    while True:
        en_curso = autor.get(f"/api/v1/queries/{qid}/runs").json()[0]
        if en_curso["status"] == "running" and (en_curso["progress_rows"] or 0) >= 200:
            break
        assert time.monotonic() < deadline, en_curso
        time.sleep(0.2)

    assert autor.post(f"/api/v1/queries/{qid}/runs/{lanzada['id']}/cancel").status_code == 202
    snapshots = _wait(migrated_engine, qid, _finished)
    assert snapshots[0].status == SnapshotStatus.CANCELLED
    assert snapshots[0].error == "Cancelada por autor"
    time.sleep(1.5)  # una cancelación no se reintenta
    assert len(_wait(migrated_engine, qid, lambda _: True)) == 1
    assert autor.get(f"/api/v1/queries/{qid}/runs").json()[0]["progress_rows"] is None
