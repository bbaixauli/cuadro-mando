from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from tests.factories import usar_sesion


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
