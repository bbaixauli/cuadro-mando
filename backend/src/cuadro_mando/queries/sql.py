"""Validación del SQL de las consultas y enlace de parámetros.

Una consulta es **una sola sentencia de lectura** (``SELECT``, ``WITH … SELECT`` o una operación de
conjuntos como ``UNION``). Se analiza con ``sqlglot`` en el dialecto del motor y se rechaza
cualquier construcción que escriba o bloquee: DML (también dentro de un ``WITH``), DDL,
``SELECT … INTO``, ``FOR UPDATE`` o comandos que ``sqlglot`` no entiende (``CALL``, PL/SQL…).
Es una primera barrera: además, las sesiones contra las fuentes son de solo lectura.

Los parámetros se escriben ``:nombre``. Para ejecutar, se sustituyen por los marcadores del driver
(``%(b1)s`` en PostgreSQL y MySQL, ``:b1`` en Oracle) sin tocar el resto del texto, de modo que el
SQL que llega a la fuente es el que escribió el usuario.
"""

from __future__ import annotations

import itertools
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError
from sqlglot.tokenizer_core import Token, TokenType

from cuadro_mando.db.models import ServerEngine

DIALECTS: dict[ServerEngine, str] = {
    ServerEngine.POSTGRESQL: "postgres",
    ServerEngine.ORACLE: "oracle",
    ServerEngine.MYSQL: "mysql",
}

_READ_ROOTS = (exp.Select, exp.SetOperation, exp.Subquery)
_FORBIDDEN: tuple[tuple[type[Any], str], ...] = (
    (exp.DML, "modifica datos"),
    (exp.DDL, "modifica la estructura de la base de datos"),
    (exp.Drop, "modifica la estructura de la base de datos"),
    (exp.Alter, "modifica la estructura de la base de datos"),
    (exp.Into, "crea una tabla (SELECT … INTO)"),
    (exp.Lock, "bloquea filas (FOR UPDATE / FOR SHARE)"),
    (exp.Command, "no es una consulta de lectura"),
)

# sqlglot avisa por el log cuando no entiende una sentencia y la trata como comando: aquí eso es
# un error de validación, no algo que registrar.
logging.getLogger("sqlglot").setLevel(logging.ERROR)


@dataclass(frozen=True, slots=True)
class SqlIssue:
    message: str
    line: int | None = None
    column: int | None = None


@dataclass(frozen=True, slots=True)
class SqlAnalysis:
    errors: list[SqlIssue] = field(default_factory=list)
    placeholders: list[str] = field(default_factory=list)
    """Parámetros (``:nombre``) por orden de aparición, sin repetir."""

    @property
    def valid(self) -> bool:
        return not self.errors


@dataclass(frozen=True, slots=True)
class _Placeholder:
    name: str
    start: int
    end: int
    """Posiciones en el texto (``end`` incluido), desde los dos puntos hasta el final del nombre."""


def _tokens(sql: str, engine: ServerEngine) -> list[Token]:
    return sqlglot.Dialect.get_or_raise(DIALECTS[engine]).tokenize(sql)


def _placeholders(tokens: list[Token]) -> list[_Placeholder]:
    """``:nombre`` es un ``:`` pegado a un identificador (no ``::``, ni dentro de textos)."""
    found = []
    for colon, name in itertools.pairwise(tokens):
        if (
            colon.token_type == TokenType.COLON
            and name.start == colon.end + 1
            and name.text.isidentifier()
            and name.token_type not in {TokenType.STRING, TokenType.IDENTIFIER}
        ):
            found.append(_Placeholder(name.text.lower(), colon.start, name.end))
    return found


def _unique(names: list[str]) -> list[str]:
    return list(dict.fromkeys(names))


def analyze(sql: str, engine: ServerEngine) -> SqlAnalysis:
    """Valida que ``sql`` sea una única sentencia de lectura y extrae sus parámetros.

    En una fuente REST, ``sql`` es la definición de la petición en JSON (``connectors.rest``).
    """
    if not sql.strip():
        return SqlAnalysis([SqlIssue("La consulta está vacía")])
    if engine == ServerEngine.REST:
        return _analyze_rest(sql)
    return _analyze_sql(sql, engine)


def _analyze_sql(sql: str, engine: ServerEngine) -> SqlAnalysis:
    try:
        tokens = _tokens(sql, engine)
        statements = [s for s in sqlglot.parse(sql, read=DIALECTS[engine]) if s is not None]
    except TokenError as exc:
        return SqlAnalysis([SqlIssue(f"SQL no válido: {exc}")])
    except ParseError as exc:
        first = exc.errors[0] if exc.errors else {}
        message = first.get("description") or str(exc).splitlines()[0]
        return SqlAnalysis(
            [SqlIssue(f"SQL no válido: {message}", first.get("line"), first.get("col"))]
        )
    placeholders = _unique([p.name for p in _placeholders(tokens)])
    if not statements:
        return SqlAnalysis([SqlIssue("La consulta está vacía")], placeholders)
    if len(statements) > 1:
        return SqlAnalysis([SqlIssue("Solo se admite una sentencia")], placeholders)
    statement = statements[0]
    errors = []
    if not isinstance(statement, _READ_ROOTS):
        errors.append(SqlIssue("Solo se admiten consultas SELECT (o WITH … SELECT)"))
    for node in statement.walk():
        for kind, reason in _FORBIDDEN:
            if isinstance(node, kind):
                errors.append(SqlIssue(f"La consulta {reason}: {node.key.upper()}"))
                break
    return SqlAnalysis(_unique_issues(errors), placeholders)


def _analyze_rest(text: str) -> SqlAnalysis:
    from cuadro_mando.connectors.rest import RestError, parse_request  # noqa: PLC0415

    try:
        request = parse_request(text)
    except RestError as exc:
        return SqlAnalysis([SqlIssue(str(exc))])
    return SqlAnalysis([], sorted(request.placeholders()))


def _unique_issues(issues: list[SqlIssue]) -> list[SqlIssue]:
    return list(dict.fromkeys(issues))


@dataclass(frozen=True, slots=True)
class BoundSql:
    sql: str
    params: dict[str, Any]


def bind(sql: str, engine: ServerEngine, values: Mapping[str, Any]) -> BoundSql:
    """SQL con los marcadores del driver y los valores de los parámetros que usa.

    ``values`` debe tener un valor (o ``None``) para cada parámetro del SQL.
    """
    placeholders = _placeholders(_tokens(sql, engine))
    bind_names = {
        name: f"b{i}" for i, name in enumerate(_unique([p.name for p in placeholders]), 1)
    }
    pyformat = engine != ServerEngine.ORACLE
    out: list[str] = []
    pos = 0

    def text(chunk: str) -> str:
        # Con parámetros, psycopg y PyMySQL interpretan «%»: hay que duplicarlo en todo el texto.
        return chunk.replace("%", "%%") if pyformat else chunk

    for p in placeholders:
        out.append(text(sql[pos : p.start]))
        name = bind_names[p.name]
        out.append(f"%({name})s" if pyformat else f":{name}")
        pos = p.end + 1
    out.append(text(sql[pos:]))
    params = {bind_names[name]: values[name] for name in bind_names}
    return BoundSql("".join(out), params)
