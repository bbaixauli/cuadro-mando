"""Introspección de esquemas, tablas, vistas y columnas en los tres motores."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from cuadro_mando.connectors import ConnectionParams, connect
from cuadro_mando.connectors.introspect import list_schemas, list_tables
from tests.integration.connectors.test_query import _params, _run
from tests.support.containers import DbParams


def _explore(params: ConnectionParams, schema: str) -> tuple[list[str], dict[str, object]]:
    conn = connect(params)
    try:
        schemas = list_schemas(conn, params.engine)
        tables = {t.name: t for t in list_tables(conn, params.engine, schema).tables}
    finally:
        conn.close()
    return schemas, tables  # type: ignore[return-value]


@pytest.fixture
def pg(postgres_db: DbParams) -> Iterator[ConnectionParams]:
    params = _params(postgres_db)
    _run(
        params,
        "DROP SCHEMA IF EXISTS explorar CASCADE",
        "CREATE SCHEMA explorar",
        "CREATE TABLE explorar.ventas (id int8 NOT NULL, importe numeric(10,2), nota text)",
        "COMMENT ON TABLE explorar.ventas IS 'Ventas diarias'",
        "CREATE VIEW explorar.resumen AS SELECT sum(importe) AS total FROM explorar.ventas",
    )
    yield params
    _run(params, "DROP SCHEMA explorar CASCADE")


def test_postgres(pg: ConnectionParams) -> None:
    schemas, tables = _explore(pg, "explorar")

    assert "explorar" in schemas
    assert "pg_catalog" not in schemas
    assert "information_schema" not in schemas
    ventas, resumen = tables["ventas"], tables["resumen"]
    assert (ventas.kind, ventas.comment) == ("table", "Ventas diarias")  # type: ignore[attr-defined]
    assert [(c.name, c.type, c.nullable) for c in ventas.columns] == [  # type: ignore[attr-defined]
        ("id", "bigint", False),
        ("importe", "numeric(10,2)", True),
        ("nota", "text", True),
    ]
    assert resumen.kind == "view"  # type: ignore[attr-defined]


@pytest.fixture
def maria(mariadb_db: DbParams) -> Iterator[ConnectionParams]:
    params = _params(mariadb_db)
    _run(
        params,
        "DROP VIEW IF EXISTS explorar_resumen",
        "DROP TABLE IF EXISTS explorar_ventas",
        """CREATE TABLE explorar_ventas (id BIGINT NOT NULL, importe DECIMAL(10,2))
           COMMENT 'Ventas diarias'""",
        "CREATE VIEW explorar_resumen AS SELECT sum(importe) AS total FROM explorar_ventas",
    )
    yield params
    _run(params, "DROP VIEW explorar_resumen", "DROP TABLE explorar_ventas")


def test_mariadb(maria: ConnectionParams) -> None:
    schemas, tables = _explore(maria, maria.database)

    assert maria.database in schemas
    assert "mysql" not in schemas
    ventas = tables["explorar_ventas"]
    assert (ventas.kind, ventas.comment) == ("table", "Ventas diarias")  # type: ignore[attr-defined]
    assert [(c.name, c.type, c.nullable) for c in ventas.columns] == [  # type: ignore[attr-defined]
        ("id", "bigint(20)", False),
        ("importe", "decimal(10,2)", True),
    ]
    assert tables["explorar_resumen"].kind == "view"  # type: ignore[attr-defined]


@pytest.fixture
def ora(oracle_db: DbParams) -> Iterator[ConnectionParams]:
    params = _params(oracle_db)
    _run(
        params,
        "BEGIN EXECUTE IMMEDIATE 'DROP VIEW explorar_resumen'; "
        "EXCEPTION WHEN OTHERS THEN NULL; END;",
        "BEGIN EXECUTE IMMEDIATE 'DROP TABLE explorar_ventas PURGE'; "
        "EXCEPTION WHEN OTHERS THEN NULL; END;",
        "CREATE TABLE explorar_ventas "
        "(id NUMBER(18) NOT NULL, importe NUMBER(10,2), nota VARCHAR2(40))",
        "COMMENT ON TABLE explorar_ventas IS 'Ventas diarias'",
        "CREATE VIEW explorar_resumen AS SELECT sum(importe) AS total FROM explorar_ventas",
    )
    yield params
    _run(params, "DROP VIEW explorar_resumen", "DROP TABLE explorar_ventas PURGE")


@pytest.mark.slow
def test_oracle(ora: ConnectionParams) -> None:
    owner = ora.username.upper()
    schemas, tables = _explore(ora, owner)

    assert owner in schemas
    assert "SYS" not in schemas
    ventas = tables["EXPLORAR_VENTAS"]
    assert (ventas.kind, ventas.comment) == ("table", "Ventas diarias")  # type: ignore[attr-defined]
    assert [(c.name, c.type, c.nullable) for c in ventas.columns] == [  # type: ignore[attr-defined]
        ("ID", "NUMBER(18,0)", False),
        ("IMPORTE", "NUMBER(10,2)", True),
        ("NOTA", "VARCHAR2(40)", True),
    ]
    assert tables["EXPLORAR_RESUMEN"].kind == "view"  # type: ignore[attr-defined]
