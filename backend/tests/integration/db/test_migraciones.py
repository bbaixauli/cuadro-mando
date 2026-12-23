from sqlalchemy import Engine, delete, inspect, select
from sqlalchemy.orm import Session

from cuadro_mando.db import migrate
from cuadro_mando.db.models import (
    Base,
    DbConnection,
    DbCredential,
    DbServer,
    SavedQuery,
    SavedQueryVersion,
)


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


def test_0022_crea_la_version_1_de_las_consultas_existentes(engine: Engine) -> None:
    with engine.begin() as conn:
        migrate.upgrade(conn)
    with Session(engine) as db:
        server = DbServer(
            name="srv-migracion", engine="postgresql", host="h", port=5432, database="d",
            tls_mode="disable",
        )  # fmt: skip
        credential = DbCredential(name="cred-migracion", username="u", password_encrypted="x")
        connection = DbConnection(name="con-migracion", server=server, credential=credential)
        db.add(
            SavedQuery(
                name="Consulta previa",
                connection=connection,
                sql_text="SELECT 1",
                parameters=[{"name": "p", "type": "text"}],
                columns=[],
            )
        )
        db.commit()
    try:
        with engine.begin() as conn:
            migrate.downgrade(conn, "0021")
            migrate.upgrade(conn)
        with Session(engine) as db:
            query = db.scalars(select(SavedQuery).where(SavedQuery.name == "Consulta previa")).one()
            version = db.scalars(
                select(SavedQueryVersion).where(SavedQueryVersion.query_id == query.id)
            ).one()
            assert query.version == 1
            assert (version.version, version.sql_text, version.connection_name) == (
                1,
                "SELECT 1",
                "con-migracion",
            )
            assert version.parameters == [{"name": "p", "type": "text"}]
    finally:
        with Session(engine) as db:
            db.execute(delete(SavedQuery).where(SavedQuery.name == "Consulta previa"))
            db.execute(delete(DbConnection).where(DbConnection.name == "con-migracion"))
            db.execute(delete(DbServer).where(DbServer.name == "srv-migracion"))
            db.execute(delete(DbCredential).where(DbCredential.name == "cred-migracion"))
            db.commit()
