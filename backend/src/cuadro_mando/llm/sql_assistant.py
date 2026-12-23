"""Asistente de consultas: de una petición en lenguaje natural a SQL, con el esquema como contexto.

Al LLM se envía la **estructura** de las tablas elegidas (nombres, tipos y comentarios). Con la
política de datos ``local`` se añaden unos pocos valores de ejemplo por columna, sacados de una
muestra acotada de cada tabla; con ``strict``, nunca datos.
El SQL que devuelve se valida con las mismas reglas que el editor (una sola sentencia de
lectura) y se devuelve para revisión: el asistente nunca ejecuta nada.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from cuadro_mando.db.models import ServerEngine
from cuadro_mando.llm.client import LlmError, Message
from cuadro_mando.llm.replies import json_object
from cuadro_mando.queries.sql import DIALECTS, SqlIssue, analyze

MAX_CONTEXT_CHARS = 60_000
MAX_COLUMNS = 300

_ENGINE_NAMES = {
    ServerEngine.POSTGRESQL: "PostgreSQL",
    ServerEngine.ORACLE: "Oracle Database (19c o posterior)",
    ServerEngine.MYSQL: "MariaDB / MySQL",
}

_SYSTEM = """\
Eres un experto en SQL para {engine}. Escribes consultas de lectura para un cuadro de mando.

Reglas:
- Devuelve UNA sola sentencia SELECT (se admite WITH … SELECT). Nunca modifiques datos ni \
estructura, ni uses FOR UPDATE, procedimientos o varias sentencias.
- Usa solo las tablas y columnas del esquema que se indica. Cualifica las tablas con su esquema.
- Usa la sintaxis de {engine}.
- Da nombres claros (alias) a las columnas calculadas.
- Si la petición habla de valores que cambian (fechas, regiones, umbrales…), usa parámetros \
con la forma :nombre (minúsculas y guiones bajos) en lugar de valores fijos.{parameters}
- No añadas límites de filas salvo que se pidan.

Responde SOLO con un objeto JSON con dos claves:
{{"sql": "<la consulta>", "explanation": "<explicación breve en español de qué hace la \
consulta y qué supuestos has hecho>"}}"""


@dataclass(frozen=True, slots=True)
class SchemaColumn:
    name: str
    type: str
    nullable: bool = True
    examples: tuple[str, ...] = ()
    """Valores de ejemplo (solo con la política de datos ``local``)."""


@dataclass(frozen=True, slots=True)
class SchemaTable:
    schema: str
    name: str
    kind: str = "table"
    comment: str | None = None
    columns: list[SchemaColumn] = field(default_factory=list)

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.name}"


@dataclass(frozen=True, slots=True)
class SchemaContext:
    text: str
    truncated: bool


@dataclass(frozen=True, slots=True)
class SqlProposal:
    sql: str
    explanation: str
    errors: list[SqlIssue]
    placeholders: list[str]
    unknown_tables: list[str]

    @property
    def valid(self) -> bool:
        return not self.errors


def describe_schema(tables: list[SchemaTable], max_chars: int = MAX_CONTEXT_CHARS) -> SchemaContext:
    """Descripción compacta de las tablas, recortada a ``max_chars``."""
    blocks: list[str] = []
    used = 0
    truncated = False
    for table in tables:
        header = f"{table.qualified} ({'vista' if table.kind == 'view' else 'tabla'})"
        if table.comment:
            header += f" -- {table.comment}"
        lines = [header]
        lines.extend(
            f"  {c.name} {c.type}{'' if c.nullable else ' NOT NULL'}"
            + (f" -- ejemplos: {', '.join(c.examples)}" if c.examples else "")
            for c in table.columns[:MAX_COLUMNS]
        )
        if len(table.columns) > MAX_COLUMNS:
            lines.append(f"  … y {len(table.columns) - MAX_COLUMNS} columnas más")
            truncated = True
        block = "\n".join(lines)
        if used + len(block) > max_chars:
            truncated = True
            break
        blocks.append(block)
        used += len(block) + 2
    return SchemaContext("\n\n".join(blocks), truncated)


MAX_EXAMPLE_CHARS = 40


def sample_query(table: SchemaTable, engine: ServerEngine) -> str:
    """``SELECT *`` de la tabla con identificadores entrecomillados (el límite lo pone quien
    la ejecuta)."""
    return (
        exp.select("*")
        .from_(exp.table_(table.name, db=table.schema, quoted=True))
        .sql(dialect=DIALECTS[engine])
    )


def examples_from_sample(
    headers: list[str], rows: list[list[object]], limit: int
) -> dict[str, tuple[str, ...]]:
    """Hasta ``limit`` valores distintos y cortos por columna, en el orden en que aparecen.

    Solo texto y booleanos: los números y fechas sueltos no ayudan a escribir el SQL."""
    found: dict[str, list[str]] = {}
    for index, name in enumerate(headers):
        values: list[str] = []
        for row in rows:
            value = row[index]
            if not isinstance(value, str | bool):
                continue
            text = str(value).replace("\n", " ").strip()
            if not text or len(text) > MAX_EXAMPLE_CHARS or text in values:
                continue
            values.append(text)
            if len(values) >= limit:
                break
        if values:
            found[name.lower()] = values
    return {k: tuple(v) for k, v in found.items()}


def sql_messages(
    engine: ServerEngine,
    context: SchemaContext,
    prompt: str,
    *,
    current_sql: str | None = None,
    parameters: list[str] | None = None,
) -> list[Message]:
    known = (
        f"\n- Ya existen estos parámetros; reutilízalos si encajan: {', '.join(parameters)}."
        if parameters
        else ""
    )
    user = [f"Esquema disponible:\n\n{context.text}"]
    if current_sql and current_sql.strip():
        user.append(f"Consulta actual (modifícala según la petición):\n\n{current_sql.strip()}")
    user.append(f"Petición: {prompt.strip()}")
    return [
        Message("system", _SYSTEM.format(engine=_ENGINE_NAMES[engine], parameters=known)),
        Message("user", "\n\n".join(user)),
    ]


def parse_reply(content: str) -> tuple[str, str]:
    """``(sql, explicación)`` de la respuesta: JSON, JSON entre ``` o un bloque ```sql."""
    text = content.strip()
    payload = json_object(text)
    if payload is not None and isinstance(payload.get("sql"), str):
        explanation = payload.get("explanation")
        return payload["sql"].strip(), explanation.strip() if isinstance(explanation, str) else ""
    sql_block = re.search(r"```sql\s*\n?(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if sql_block:
        rest = (text[: sql_block.start()] + text[sql_block.end() :]).strip()
        return sql_block.group(1).strip(), rest
    if re.match(r"(?is)^\s*(select|with)\b", text):
        return text, ""
    raise LlmError("El LLM no ha devuelto una consulta SQL.")


def referenced_tables(sql: str, engine: ServerEngine) -> set[str]:
    """Tablas que usa la consulta (``esquema.tabla`` o ``tabla``, en minúsculas), sin las CTE."""
    try:
        statement = sqlglot.parse_one(sql, read=DIALECTS[engine])
    except SqlglotError:
        return set()
    ctes = {cte.alias_or_name.lower() for cte in statement.find_all(exp.CTE)}
    found = set()
    for table in statement.find_all(exp.Table):
        name = table.name.lower()
        if not name or (not table.db and name in ctes):
            continue
        found.add(f"{table.db.lower()}.{name}" if table.db else name)
    return found


def check_proposal(
    sql: str, explanation: str, engine: ServerEngine, tables: list[SchemaTable]
) -> SqlProposal:
    """Valida el SQL propuesto y señala las tablas que no estaban en el contexto."""
    analysis = analyze(sql, engine)
    allowed = {t.qualified.lower() for t in tables} | {t.name.lower() for t in tables}
    unknown = sorted(t for t in referenced_tables(sql, engine) if t not in allowed)
    return SqlProposal(
        sql=sql,
        explanation=explanation,
        errors=analysis.errors,
        placeholders=analysis.placeholders,
        unknown_tables=unknown,
    )
