from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine

from cuadro_mando.db import migrate
from cuadro_mando.db.engine import create_engine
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
