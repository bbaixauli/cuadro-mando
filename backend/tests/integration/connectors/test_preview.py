"""Vista previa de consultas con parámetros contra los tres motores."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator

import pytest

from cuadro_mando.connectors import ConnectionParams
from cuadro_mando.connectors.pool import ConnectionPool
from cuadro_mando.connectors.query import QueryLimits, execute
from cuadro_mando.db.models import ServerEngine
from cuadro_mando.queries.params import ParameterDef, ParamType
from cuadro_mando.queries.service import preview
from tests.integration.connectors.test_query import _params, _run
from tests.support.containers import DbParams

PARAMS = [
    ParameterDef(name="minimo", type=ParamType.INTEGER),
    ParameterDef(name="desde", type=ParamType.DATE, default="2026-01-01"),
    ParameterDef(name="patron", required=False),
]
SQL = """
    SELECT n, fecha, '50%' AS porcentaje, n AS n
    FROM numeros_pv
    WHERE n >= :minimo AND fecha >= :desde AND (:patron IS NULL OR etiqueta LIKE :patron)
    ORDER BY 1
"""


def _setup(params: ConnectionParams, engine: ServerEngine) -> None:
    drop = {
        ServerEngine.ORACLE: "BEGIN EXECUTE IMMEDIATE 'DROP TABLE numeros_pv'; "
        "EXCEPTION WHEN OTHERS THEN NULL; END;",
    }.get(engine, "DROP TABLE IF EXISTS numeros_pv")
    date_type = "DATE"
    _run(
        params,
        drop,
        f"CREATE TABLE numeros_pv (n INTEGER, fecha {date_type}, etiqueta VARCHAR(20))",
        *(
            f"INSERT INTO numeros_pv VALUES ({i}, DATE '2026-01-{i:02d}', 'fila {i}')"
            for i in range(1, 26)
        ),
    )


@pytest.fixture(
    scope="module",
    params=[
        pytest.param("postgres_db", id="postgres"),
        pytest.param("mariadb_db", id="mariadb"),
        pytest.param("oracle_db", id="oracle", marks=pytest.mark.slow),
    ],
)
def pool(request: pytest.FixtureRequest) -> Iterator[ConnectionPool]:
    db: DbParams = request.getfixturevalue(request.param)
    params = _params(db)
    if params.engine == ServerEngine.POSTGRESQL:
        _run(params, "CREATE SCHEMA IF NOT EXISTS vista_previa")
        params = _params(db, schema="vista_previa")
    _setup(params, params.engine)
    pool = ConnectionPool(params, max_size=1, acquire_timeout=10, idle_seconds=300)
    yield pool
    pool.close()
    if params.engine == ServerEngine.POSTGRESQL:
        _run(_params(db), "DROP SCHEMA vista_previa CASCADE")
    elif params.engine == ServerEngine.ORACLE:
        _run(params, "DROP TABLE numeros_pv")
    else:
        _run(params, "DROP TABLE numeros_pv")


def _sql(engine: ServerEngine) -> str:
    if engine == ServerEngine.POSTGRESQL:
        return SQL.replace(":patron IS NULL", "CAST(:patron AS text) IS NULL")
    return SQL


def test_vista_previa_con_parametros_y_limite(pool: ConnectionPool) -> None:
    engine = pool.params.engine
    resultado = preview(pool, _sql(engine), PARAMS, {"minimo": "3"}, 5, 30)

    assert [c.name.lower() for c in resultado.columns] == ["n", "fecha", "porcentaje", "n"]
    assert resultado.truncated
    assert len(resultado.rows) == 5
    primera = resultado.rows[0]
    assert int(primera[0]) == 3
    assert str(primera[1]).startswith("2026-01-03")
    assert primera[2] == "50%"  # el «%» del texto no se toca al enlazar
    assert primera[3] == primera[0]  # columnas repetidas, cada una con su valor


def test_vista_previa_filtra_con_parametro_opcional(pool: ConnectionPool) -> None:
    engine = pool.params.engine
    resultado = preview(pool, _sql(engine), PARAMS, {"minimo": 1, "patron": "fila 2%"}, 100, 30)
    assert [int(r[0]) for r in resultado.rows] == [2, *range(20, 26)]
    assert not resultado.truncated


def test_la_conexion_vuelve_al_pool_sin_limite_ni_timeout(pool: ConnectionPool) -> None:
    engine = pool.params.engine
    preview(pool, _sql(engine), PARAMS, {"minimo": 1}, 2, 7)
    # La misma conexión (pool de 1) lee después el resultado entero.
    with pool.connection() as conn:
        tabla = execute(conn, engine, "SELECT n FROM numeros_pv", limits=QueryLimits()).table()
        assert tabla.num_rows == 25
        if engine == ServerEngine.ORACLE:
            assert conn.call_timeout != 7000  # type: ignore[attr-defined]


def test_sesion_de_solo_lectura(pool: ConnectionPool) -> None:
    engine = pool.params.engine
    if engine == ServerEngine.ORACLE:
        # Oracle no tiene sesiones de solo lectura (las transacciones READ ONLY fallan con
        # ORA-01466 tras recargar tablas): ahí protege el validador y un usuario de solo lectura.
        pytest.skip("Oracle: sin sesiones de solo lectura")
    with pool.connection() as conn:
        execute(conn, engine, "SELECT n FROM numeros_pv", limits=QueryLimits()).close()
        cursor = conn.cursor()
        # Ni siquiera saltándose el validador: la sesión no permite escribir.
        with pytest.raises(Exception, match=r"(?i)read.only"):
            cursor.execute("DELETE FROM numeros_pv")


def test_fechas_de_parametros(pool: ConnectionPool) -> None:
    engine = pool.params.engine
    resultado = preview(
        pool, _sql(engine), PARAMS, {"minimo": 1, "desde": dt.date(2026, 1, 24)}, 100, 30
    )
    assert [int(r[0]) for r in resultado.rows] == [24, 25]
