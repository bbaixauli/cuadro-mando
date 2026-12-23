"""Conectores contra los tres motores: tipos, lectura por lotes, límites, timeouts y TLS."""

from __future__ import annotations

import datetime as dt
import decimal
import gc
import os
from collections.abc import Iterator
from dataclasses import replace

import pyarrow as pa
import pytest

from cuadro_mando.connectors import ConnectionParams, connect
from cuadro_mando.connectors.query import QueryLimits, execute
from cuadro_mando.db.models import ServerEngine, TlsMode
from cuadro_mando.diagnostics.databases import probe_connection
from tests.support.containers import DbParams, TlsDbParams
from tests.support.tls import create_server_cert

ENGINES = {"postgres": ServerEngine.POSTGRESQL, "mariadb": ServerEngine.MYSQL}
LARGO = "texto largo ñ " * 1000  # > 4000 caracteres: CLOB en Oracle


def _params(db: DbParams, **extra: object) -> ConnectionParams:
    engine = {"postgres": ServerEngine.POSTGRESQL, "mariadb": ServerEngine.MYSQL}.get(
        db.engine, ServerEngine.ORACLE
    )
    return replace(
        ConnectionParams(
            engine=engine,
            host=db.host,
            port=db.port,
            database=db.database,
            username=db.user,
            password=db.password,
        ),
        **extra,  # type: ignore[arg-type]
    )


def _run(params: ConnectionParams, *statements: str) -> None:
    conn = connect(replace(params, read_only=False))
    try:
        cursor = conn.cursor()
        for sql in statements:
            cursor.execute(sql)
        cursor.close()
        commit = getattr(conn, "commit", None)
        if commit:
            commit()
    finally:
        conn.close()


def _table(params: ConnectionParams, sql: str, **limits: object) -> pa.Table:
    conn = connect(params)
    try:
        return execute(conn, params.engine, sql, limits=QueryLimits(**limits)).table()  # type: ignore[arg-type]
    finally:
        conn.close()


# --- PostgreSQL --------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def pg(postgres_db: DbParams) -> Iterator[ConnectionParams]:
    # Esquema propio: el mismo PostgreSQL puede ser la BBDD interna de otras pruebas.
    _run(_params(postgres_db), "CREATE SCHEMA IF NOT EXISTS conectores")
    params = _params(postgres_db, schema="conectores")
    _run(
        params,
        "DROP TABLE IF EXISTS tipos",
        """CREATE TABLE tipos (
            id int8, entero int4, pequeno int2, real float8, importe numeric(12,2),
            numero numeric, texto varchar(50), largo text, fecha date, momento timestamp,
            momento_tz timestamptz, hora time, binario bytea, logico bool, datos jsonb,
            ident uuid, intervalo interval)""",
        f"""INSERT INTO tipos VALUES (
            1, 42, 7, 1.5, 1234.5, 3.14159, 'hola', '{LARGO}', '2026-03-01',
            '2026-03-01 10:20:30.123456', '2026-03-01 10:20:30+02', '10:20:30', '\\x0102',
            true, '{{"a": [1, 2]}}', '00000000-0000-0000-0000-000000000001', '2 days 03:00:00')""",
        "INSERT INTO tipos (id) VALUES (2)",
        "DROP TABLE IF EXISTS numeros",
        "CREATE TABLE numeros AS SELECT generate_series(1, 25) AS n",
    )
    yield params
    _run(_params(postgres_db), "DROP SCHEMA conectores CASCADE")


def test_postgres_tipos(pg: ConnectionParams) -> None:
    tabla = _table(pg, "SELECT * FROM tipos ORDER BY id")

    tipos = dict(zip(tabla.schema.names, tabla.schema.types, strict=True))
    assert tipos == {
        "id": pa.int64(),
        "entero": pa.int64(),
        "pequeno": pa.int64(),
        "real": pa.float64(),
        "importe": pa.decimal128(12, 2),
        "numero": pa.float64(),
        "texto": pa.string(),
        "largo": pa.string(),
        "fecha": pa.date32(),
        "momento": pa.timestamp("us"),
        "momento_tz": pa.timestamp("us", tz="UTC"),
        "hora": pa.time64("us"),
        "binario": pa.binary(),
        "logico": pa.bool_(),
        "datos": pa.string(),
        "ident": pa.string(),
        "intervalo": pa.duration("us"),
    }
    fila, nula = tabla.to_pylist()
    assert fila["importe"] == decimal.Decimal("1234.50")
    assert fila["largo"] == LARGO
    assert fila["momento"] == dt.datetime(2026, 3, 1, 10, 20, 30, 123456)
    assert fila["momento_tz"] == dt.datetime(2026, 3, 1, 8, 20, 30, tzinfo=dt.UTC)
    assert fila["binario"] == b"\x01\x02"
    assert fila["datos"] == '{"a": [1, 2]}'
    assert fila["ident"] == "00000000-0000-0000-0000-000000000001"
    assert fila["intervalo"] == dt.timedelta(days=2, hours=3)
    assert all(v is None for k, v in nula.items() if k != "id")


def test_postgres_lotes_y_limite(pg: ConnectionParams) -> None:
    conn = connect(pg)
    try:
        flujo = execute(
            conn, pg.engine, "SELECT n FROM numeros ORDER BY n", limits=QueryLimits(batch_size=10)
        )
        tamanos = [b.num_rows for b in flujo.batches()]
        assert tamanos == [10, 10, 5]
        assert (flujo.rows, flujo.truncated) == (25, False)

        cortado = execute(
            conn,
            pg.engine,
            "SELECT n FROM numeros ORDER BY n",
            limits=QueryLimits(max_rows=12, batch_size=5),
        )
        assert sum(b.num_rows for b in cortado.batches()) == 12
        assert cortado.truncated

        justo = execute(conn, pg.engine, "SELECT n FROM numeros", limits=QueryLimits(max_rows=25))
        justo.table()
        assert (justo.rows, justo.truncated) == (25, False)
    finally:
        conn.close()


def test_postgres_parametros_enlazados(pg: ConnectionParams) -> None:
    conn = connect(pg)
    try:
        tabla = execute(
            conn, pg.engine, "SELECT n FROM numeros WHERE n > %(desde)s ORDER BY n", {"desde": 23}
        ).table()
    finally:
        conn.close()

    assert tabla.column("n").to_pylist() == [24, 25]


def test_postgres_timeout_por_consulta(pg: ConnectionParams) -> None:
    import psycopg  # noqa: PLC0415

    conn = connect(pg)
    try:
        with pytest.raises(psycopg.errors.QueryCanceled):
            execute(
                conn, pg.engine, "SELECT pg_sleep(5)", limits=QueryLimits(timeout_seconds=1)
            ).table()
    finally:
        conn.close()


def test_postgres_sesion_de_solo_lectura(pg: ConnectionParams) -> None:
    import psycopg  # noqa: PLC0415

    conn = connect(pg)
    try:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.cursor().execute("CREATE TABLE no_permitida (x int)")
    finally:
        conn.close()


def test_postgres_resultado_vacio_conserva_el_esquema(pg: ConnectionParams) -> None:
    tabla = _table(pg, "SELECT id, importe FROM tipos WHERE false")

    assert tabla.num_rows == 0
    assert tabla.schema.types == [pa.int64(), pa.decimal128(12, 2)]


# --- MariaDB -----------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def maria(mariadb_db: DbParams) -> Iterator[ConnectionParams]:
    params = _params(mariadb_db)
    _run(
        params,
        "DROP TABLE IF EXISTS tipos",
        """CREATE TABLE tipos (
            id BIGINT, entero INT, pequeno TINYINT, real_ DOUBLE, importe DECIMAL(12,2),
            texto VARCHAR(50), largo LONGTEXT, fecha DATE, momento DATETIME(6), hora TIME,
            binario BLOB, datos JSON) CHARACTER SET utf8mb4""",
        f"""INSERT INTO tipos VALUES (
            1, 42, 7, 1.5, 1234.5, 'hola', '{LARGO}', '2026-03-01',
            '2026-03-01 10:20:30.123456', '10:20:30', X'0102', '{{"a": [1, 2]}}')""",
        "INSERT INTO tipos (id) VALUES (2)",
        "DROP TABLE IF EXISTS numeros",
        "CREATE TABLE numeros AS SELECT seq AS n FROM seq_1_to_25",
    )
    yield params
    _run(params, "DROP TABLE tipos", "DROP TABLE numeros")


def test_mariadb_tipos(maria: ConnectionParams) -> None:
    tabla = _table(maria, "SELECT * FROM tipos ORDER BY id")

    tipos = dict(zip(tabla.schema.names, tabla.schema.types, strict=True))
    assert tipos["id"] == pa.int64()
    assert tipos["pequeno"] == pa.int64()
    assert tipos["real_"] == pa.float64()
    assert pa.types.is_decimal(tipos["importe"])
    assert tipos["importe"].scale == 2
    assert tipos["texto"] == pa.string()
    assert tipos["largo"] == pa.string()
    assert tipos["fecha"] == pa.date32()
    assert tipos["momento"] == pa.timestamp("us")
    assert tipos["hora"] == pa.duration("us")
    assert tipos["binario"] == pa.binary()
    assert tipos["datos"] == pa.string()
    fila, nula = tabla.to_pylist()
    assert fila["importe"] == decimal.Decimal("1234.50")
    assert fila["largo"] == LARGO
    assert fila["momento"] == dt.datetime(2026, 3, 1, 10, 20, 30, 123456)
    assert fila["hora"] == dt.timedelta(hours=10, minutes=20, seconds=30)
    assert fila["binario"] == b"\x01\x02"
    assert all(v is None for k, v in nula.items() if k != "id")


def test_mariadb_lotes_limite_y_parametros(maria: ConnectionParams) -> None:
    conn = connect(maria)
    try:
        flujo = execute(
            conn,
            maria.engine,
            "SELECT n FROM numeros WHERE n > %(desde)s ORDER BY n",
            {"desde": 5},
            QueryLimits(batch_size=6, max_rows=15),
        )
        assert [b.num_rows for b in flujo.batches()] == [6, 6, 3]
        assert flujo.truncated
    finally:
        conn.close()


def test_mariadb_timeout_y_solo_lectura(maria: ConnectionParams) -> None:
    import pymysql  # noqa: PLC0415

    conn = connect(maria)
    try:
        with pytest.raises(pymysql.err.OperationalError):
            execute(
                conn,
                maria.engine,
                "SELECT SLEEP(5) FROM numeros",
                limits=QueryLimits(timeout_seconds=1),
            ).table()
    finally:
        conn.close()
    conn = connect(maria)
    try:
        with pytest.raises(pymysql.err.MySQLError):
            conn.cursor().execute("INSERT INTO numeros VALUES (99)")
    finally:
        conn.close()


# --- Oracle ------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def ora(oracle_db: DbParams) -> Iterator[ConnectionParams]:
    params = _params(oracle_db)
    largo = " || ".join(f"TO_CLOB('{LARGO[i : i + 1000]}')" for i in range(0, len(LARGO), 1000))
    _run(
        params,
        "BEGIN EXECUTE IMMEDIATE 'DROP TABLE tipos'; EXCEPTION WHEN OTHERS THEN NULL; END;",
        """CREATE TABLE tipos (
            id NUMBER(18), entero NUMBER(9), real_ BINARY_DOUBLE, importe NUMBER(12,2),
            numero NUMBER, grande NUMBER(30), texto VARCHAR2(50), largo CLOB, fecha DATE,
            momento TIMESTAMP, momento_tz TIMESTAMP WITH TIME ZONE, binario BLOB, crudo RAW(4))""",
        f"""INSERT INTO tipos VALUES (
            1, 42, 1.5, 1234.5, 3.14159, 123456789012345678901234567890, 'hola', {largo},
            DATE '2026-03-01', TIMESTAMP '2026-03-01 10:20:30.123456',
            TIMESTAMP '2026-03-01 10:20:30 +02:00', HEXTORAW('0102'), HEXTORAW('0A0B'))""",
        "INSERT INTO tipos (id) VALUES (2)",
    )
    yield params
    _run(params, "DROP TABLE tipos PURGE")


@pytest.mark.slow
def test_oracle_tipos(ora: ConnectionParams) -> None:
    tabla = _table(ora, "SELECT * FROM tipos ORDER BY id")

    tipos = dict(zip(tabla.schema.names, tabla.schema.types, strict=True))
    assert tipos == {
        "ID": pa.int64(),
        "ENTERO": pa.int64(),
        "REAL_": pa.float64(),
        "IMPORTE": pa.decimal128(12, 2),
        "NUMERO": pa.float64(),
        "GRANDE": pa.decimal128(30, 0),
        "TEXTO": pa.string(),
        "LARGO": pa.string(),
        "FECHA": pa.timestamp("us"),
        "MOMENTO": pa.timestamp("us"),
        "MOMENTO_TZ": pa.timestamp("us", tz="UTC"),
        "BINARIO": pa.binary(),
        "CRUDO": pa.binary(),
    }
    fila, nula = tabla.to_pylist()
    assert fila["IMPORTE"] == decimal.Decimal("1234.50")
    assert fila["GRANDE"] == decimal.Decimal("123456789012345678901234567890")
    assert fila["NUMERO"] == pytest.approx(3.14159)
    assert fila["LARGO"] == LARGO
    assert fila["FECHA"] == dt.datetime(2026, 3, 1)
    assert fila["MOMENTO"] == dt.datetime(2026, 3, 1, 10, 20, 30, 123456)
    assert fila["BINARIO"] == b"\x01\x02"
    assert all(v is None for k, v in nula.items() if k != "ID")


@pytest.mark.slow
@pytest.mark.skipif(
    bool(os.environ.get("TEST_ORACLE_URL")), reason="usa SYSTEM y el SID del contenedor"
)
# python-oracledb no cierra el socket cuando el listener rechaza el SID.
@pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")
def test_oracle_por_sid(oracle_db: DbParams) -> None:
    """Oracle Free: SID «FREE» (la CDB, donde está SYSTEM); «FREEPDB1» solo es servicio."""
    system = _params(oracle_db, username="system", database="FREE", use_sid=True)
    resultado = probe_connection(system)
    assert resultado.ok, resultado.error
    assert resultado.server_version

    # «FREEPDB1» es un servicio, no un SID: el listener lo rechaza.
    assert not probe_connection(replace(system, database="FREEPDB1")).ok
    assert probe_connection(replace(system, database="FREEPDB1", use_sid=False)).ok
    gc.collect()  # el socket que deja abierto, dentro de esta prueba


def test_oracle_lotes_limite_y_parametros(ora: ConnectionParams) -> None:
    conn = connect(ora)
    try:
        flujo = execute(
            conn,
            ora.engine,
            "SELECT level AS n FROM dual WHERE level > :desde CONNECT BY level <= 25",
            {"desde": 5},
            QueryLimits(batch_size=8, max_rows=18),
        )
        assert [b.num_rows for b in flujo.batches()] == [8, 8, 2]
        assert flujo.truncated
    finally:
        conn.close()


@pytest.mark.slow
def test_oracle_timeout_por_consulta(ora: ConnectionParams) -> None:
    import oracledb  # noqa: PLC0415

    sql = (
        "WITH FUNCTION espera RETURN NUMBER IS BEGIN DBMS_SESSION.SLEEP(5); RETURN 1; END; "
        "SELECT espera FROM dual"
    )
    conn = connect(ora)
    try:
        with pytest.raises(oracledb.Error):
            execute(conn, ora.engine, sql, limits=QueryLimits(timeout_seconds=1)).table()
    finally:
        conn.close()


# --- TLS ---------------------------------------------------------------------------------------


def _tls_params(tls: TlsDbParams, mode: TlsMode, ca: str | None) -> ConnectionParams:
    return _params(tls.db, host=tls.hostname, tls_mode=mode, ca_cert=ca)


def test_tls_verificando_con_la_ca_de_la_conexion(postgres_tls: TlsDbParams) -> None:
    ca = postgres_tls.ca_file.read_text()

    resultado = probe_connection(_tls_params(postgres_tls, TlsMode.VERIFY, ca))

    assert resultado.ok, resultado.error
    conn = connect(_tls_params(postgres_tls, TlsMode.VERIFY, ca))
    try:
        ssl_on = execute(
            conn,
            ServerEngine.POSTGRESQL,
            "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()",
        ).table()
    finally:
        conn.close()
    assert ssl_on.column("ssl").to_pylist() == [True]


def test_tls_con_otra_ca_falla(postgres_tls: TlsDbParams, tmp_path: object) -> None:
    from pathlib import Path  # noqa: PLC0415

    otra = create_server_cert(Path(str(tmp_path)), ["localhost"]).ca_file.read_text()

    resultado = probe_connection(_tls_params(postgres_tls, TlsMode.VERIFY, otra))

    assert not resultado.ok
    assert "certificate" in (resultado.error or "").lower()


def test_tls_sin_verificar_conecta_sin_ca(postgres_tls: TlsDbParams) -> None:
    resultado = probe_connection(_tls_params(postgres_tls, TlsMode.REQUIRE, None))

    assert resultado.ok, resultado.error
