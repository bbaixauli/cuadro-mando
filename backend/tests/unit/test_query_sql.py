"""Validador de SQL de solo lectura y enlace de parámetros."""

from __future__ import annotations

import pytest

from cuadro_mando.db.models import ServerEngine
from cuadro_mando.queries.sql import analyze, bind

PG = ServerEngine.POSTGRESQL
ORA = ServerEngine.ORACLE
MY = ServerEngine.MYSQL


@pytest.mark.parametrize(
    ("engine", "sql"),
    [
        (PG, "SELECT 1"),
        (PG, "select * from ventas where fecha >= :desde;"),
        (PG, "WITH t AS (SELECT 1 AS a) SELECT a FROM t"),
        (PG, "SELECT 1 UNION ALL SELECT 2"),
        (PG, "(SELECT 1)"),
        (PG, "SELECT a::int, '%' || b FROM t WHERE c LIKE 'x%'"),
        (ORA, "SELECT * FROM dual FETCH FIRST 5 ROWS ONLY"),
        (ORA, "SELECT q'[it's]' FROM dual"),
        (MY, "SELECT `a` FROM `t` LIMIT 10"),
        (PG, "SELECT 1 -- DELETE FROM t\n"),
        (PG, "SELECT 'DROP TABLE t' AS texto"),
    ],
)
def test_consultas_de_lectura_validas(engine: ServerEngine, sql: str) -> None:
    resultado = analyze(sql, engine)
    assert resultado.valid, resultado.errors


@pytest.mark.parametrize(
    ("engine", "sql", "mensaje"),
    [
        (PG, "", "vacía"),
        (PG, "-- solo un comentario", "vacía"),
        (PG, "SELECT 1; SELECT 2", "una sentencia"),
        (PG, "SELECT 1; DELETE FROM t", "una sentencia"),
        (PG, "DELETE FROM t", "SELECT"),
        (PG, "UPDATE t SET a = 1", "SELECT"),
        (PG, "INSERT INTO t VALUES (1)", "SELECT"),
        (PG, "DROP TABLE t", "estructura"),
        (PG, "CREATE TABLE t (a int)", "estructura"),
        (PG, "TRUNCATE TABLE t", "SELECT"),
        (PG, "GRANT ALL ON t TO x", "SELECT"),
        (PG, "WITH x AS (DELETE FROM t RETURNING *) SELECT * FROM x", "modifica datos"),
        (PG, "SELECT * INTO copia FROM t", "SELECT … INTO"),
        (PG, "SELECT * FROM t FOR UPDATE", "bloquea"),
        (PG, "CALL proc()", "lectura"),
        (PG, "EXPLAIN ANALYZE DELETE FROM t", "lectura"),
        (ORA, "BEGIN NULL; END;", "no válido"),
        (MY, "SELECT * FROM t INTO OUTFILE '/tmp/x'", "no válido"),
        (PG, "SELECT FROM WHERE", "no válido"),
    ],
)
def test_rechaza_lo_que_no_es_una_lectura(engine: ServerEngine, sql: str, mensaje: str) -> None:
    resultado = analyze(sql, engine)
    assert not resultado.valid
    assert any(mensaje in e.message for e in resultado.errors), resultado.errors


def test_errores_de_sintaxis_con_posicion() -> None:
    resultado = analyze("SELECT a FROM t WHERE (", PG)
    assert not resultado.valid
    assert resultado.errors[0].line == 1


def test_extrae_parametros_sin_repetir_y_sin_textos_ni_casts() -> None:
    sql = """
        SELECT a::text, ':falso' AS t, "col:x"
        FROM t
        WHERE b = :Desde AND c <= :hasta -- :comentario
          AND d = :desde
    """
    assert analyze(sql, PG).placeholders == ["desde", "hasta"]


def test_enlace_postgres_y_mysql_duplica_porcentajes() -> None:
    sql = "SELECT '50%' AS p, a FROM t WHERE b LIKE :patron AND c = :n AND d = :patron"
    for engine in (PG, MY):
        enlazado = bind(sql, engine, {"patron": "x%", "n": 3})
        assert enlazado.sql == (
            "SELECT '50%%' AS p, a FROM t WHERE b LIKE %(b1)s AND c = %(b2)s AND d = %(b1)s"
        )
        assert enlazado.params == {"b1": "x%", "b2": 3}


def test_enlace_oracle_renombra_parametros() -> None:
    # Los nombres se renombran: algunos (p. ej. :date) no son válidos como variables en Oracle.
    enlazado = bind("SELECT '%' FROM dual WHERE x = :date", ORA, {"date": 1})
    assert enlazado.sql == "SELECT '%' FROM dual WHERE x = :b1"
    assert enlazado.params == {"b1": 1}


def test_enlace_sin_parametros_conserva_el_texto() -> None:
    assert bind("SELECT 1", ORA, {}).sql == "SELECT 1"
    assert bind("SELECT 1", PG, {}).params == {}
