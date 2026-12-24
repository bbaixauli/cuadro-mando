from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import pytest
from dramatiq import Worker
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session

from cuadro_mando.auth.service import create_local_user
from cuadro_mando.config import Settings
from cuadro_mando.db.models import (
    AppConfig,
    AuditEvent,
    Dashboard,
    Dataset,
    DatasetRowRule,
    DatasetSnapshot,
    DbConnection,
    DbCredential,
    DbServer,
    DeliveryTarget,
    HomeFeatured,
    InternalTable,
    Role,
    SavedQuery,
    User,
    UserSession,
)
from cuadro_mando.jobs.tasks import Jobs
from cuadro_mando.main import create_app
from tests.integration.connectors.test_query import _params, _run
from tests.support.containers import DbParams
from tests.unit.api.conftest import make_settings

ADMIN_PASSWORD = "Clave-Inicial-2026"
MASTER_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="  # 32 bytes, solo para pruebas
USER_PASSWORD = "Usuario-Normal-2026"


@pytest.fixture
def settings(internal_db: DbParams, redis_url: str, tmp_path: Path) -> Settings:
    return make_settings(
        database={"url": internal_db.sqlalchemy_url},
        redis={"url": redis_url},
        auth={"max_failed_logins": 3, "lockout_minutes": 15},
        secrets={"master_key": MASTER_KEY},
        storage={"path": tmp_path / "datasets"},
    )


@pytest.fixture
def clean_users(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as db, db.begin():
        db.execute(delete(Role))  # en cascada: permisos, asignaciones y permisos por objeto
        db.execute(delete(UserSession))
        # Los objetos del sistema (cuadro de uso y dataset de auditoría) se conservan, sin datos.
        db.execute(delete(Dashboard).where(Dashboard.system_key.is_(None)))
        db.execute(update(Dataset).values(current_snapshot_id=None))
        db.execute(
            delete(DatasetSnapshot).where(
                DatasetSnapshot.dataset_id.in_(
                    select(Dataset.id).where(Dataset.system_key.is_not(None))
                )
            )
        )
        db.execute(delete(DatasetRowRule))  # pueden apuntar a tablas internas
        db.execute(delete(SavedQuery))  # en cascada: datasets y snapshots
        db.execute(delete(InternalTable))  # en cascada: filas, datasets y snapshots
        db.execute(delete(User))
        db.execute(delete(DbConnection))
        db.execute(delete(DbServer))
        db.execute(delete(DeliveryTarget))  # tras las consultas, que borran sus envíos
        db.execute(delete(DbCredential))
        db.execute(delete(AuditEvent))  # borrado masivo: no pasa por la protección del ORM
        db.execute(delete(AppConfig).where(AppConfig.name.like("appearance%")))
        db.execute(delete(AppConfig).where(AppConfig.name.like("settings.%")))
        db.execute(delete(AppConfig).where(AppConfig.name.like("home.%")))
        db.execute(delete(HomeFeatured))


@pytest.fixture
def app(settings: Settings, clean_users: None) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def new_client(app: FastAPI, client: TestClient) -> Iterator[Callable[[], TestClient]]:
    """Crea clientes adicionales (otro navegador) para la misma aplicación.

    Requiere ``client``: comparten su ciclo de vida (``lifespan``). Abrir cada cliente con
    ``with`` volvería a ejecutarlo y, al cerrarse, dejaría ``app.state`` apuntando a un engine
    ya liberado cuyas conexiones nuevas nunca se cerrarían.
    """
    clients: list[TestClient] = []

    def factory() -> TestClient:
        c = TestClient(app)
        clients.append(c)
        return c

    yield factory
    for c in clients:
        c.close()


@pytest.fixture
def add_user(migrated_engine: Engine, settings: Settings) -> Callable[..., int]:
    def factory(username: str, password: str = USER_PASSWORD, **kwargs: object) -> int:
        with Session(migrated_engine) as db, db.begin():
            values: dict[str, object] = {"must_change_password": False} | kwargs
            user = create_local_user(
                db,
                settings.auth,
                username=username,
                display_name=username.title(),
                password=password,
                **values,  # type: ignore[arg-type]
            )
            return user.id

    return factory


@pytest.fixture
def add_role(migrated_engine: Engine) -> Callable[..., int]:
    """Crea un rol con permisos globales y, opcionalmente, se lo asigna a usuarios."""

    def factory(
        name: str,
        permissions: Iterable[str] = (),
        users: Iterable[int] = (),
        ldap_groups: Iterable[str] = (),
    ) -> int:
        with Session(migrated_engine) as db, db.begin():
            role = Role(name=name)
            role.permissions = set(permissions)
            role.ldap_groups = list(ldap_groups)
            role.users = [db.get_one(User, user_id) for user_id in users]
            db.add(role)
            db.flush()
            return role.id

    return factory


def login(client: TestClient, username: str, password: str) -> dict[str, object]:
    """Inicia sesión y deja configurada la cabecera CSRF en el cliente."""
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    client.headers["X-CSRF-Token"] = str(body["csrf_token"])
    return body


# --- Worker (pruebas de la planificación y de los envíos) ---------------------------------------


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
