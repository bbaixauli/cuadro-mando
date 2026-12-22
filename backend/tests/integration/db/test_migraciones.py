from sqlalchemy import Engine, inspect

from cuadro_mando.db import migrate
from cuadro_mando.db.models import Base


def _tables(engine: Engine) -> set[str]:
    return {t.lower() for t in inspect(engine).get_table_names()}


def test_upgrade_downgrade_upgrade(engine: Engine) -> None:
    with engine.begin() as conn:
        migrate.upgrade(conn)
    assert set(Base.metadata.tables) <= _tables(engine)

    with engine.begin() as conn:
        migrate.downgrade(conn, "base")
    assert _tables(engine) & set(Base.metadata.tables) == set()

    with engine.begin() as conn:
        migrate.upgrade(conn)
    assert set(Base.metadata.tables) <= _tables(engine)


def test_modelos_coinciden_con_migraciones(migrated_engine: Engine) -> None:
    """Equivale a ``alembic check``: no hay cambios en los modelos sin migración."""
    with migrated_engine.connect() as conn:
        migrate.check(conn)
