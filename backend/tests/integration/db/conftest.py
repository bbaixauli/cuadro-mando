from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from cuadro_mando.db import migrate
from cuadro_mando.db.engine import create_engine
from tests.factories import usar_sesion
from tests.support.containers import DbParams


@pytest.fixture(scope="session")
def engine(internal_db: DbParams) -> Iterator[Engine]:
    eng = create_engine(internal_db.sqlalchemy_url)
    yield eng
    eng.dispose()


@pytest.fixture
def migrated_engine(engine: Engine) -> Engine:
    """Engine con la BBDD interna migrada a la última versión."""
    with engine.begin() as conn:
        migrate.upgrade(conn)
    return engine


@pytest.fixture
def session(migrated_engine: Engine) -> Iterator[Session]:
    """Sesión dentro de una transacción que se revierte al terminar la prueba."""
    with migrated_engine.connect() as conn:
        trans = conn.begin()
        with Session(bind=conn, join_transaction_mode="create_savepoint") as s:
            yield s
        trans.rollback()


@pytest.fixture
def factories(session: Session) -> Iterator[None]:
    usar_sesion(session)
    yield
    usar_sesion(None)
