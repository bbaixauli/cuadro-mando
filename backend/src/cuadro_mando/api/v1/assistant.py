"""Asistentes con LLM para crear consultas (y cuadros de mando).

Las propuestas se devuelven para revisión: nunca se guardan ni se ejecutan solas.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import AppError, ErrorResponse
from cuadro_mando.api.v1.connections import ConnectionsReader
from cuadro_mando.api.v1.explorer import load_tables
from cuadro_mando.audit import AuditDep, AuditObjectType
from cuadro_mando.db.models import ServerEngine
from cuadro_mando.llm.client import LlmDisabledError, LlmUseCase
from cuadro_mando.llm.service import LlmClientDep, ask
from cuadro_mando.llm.sql_assistant import (
    SchemaColumn,
    SchemaTable,
    check_proposal,
    describe_schema,
    parse_reply,
    sql_messages,
)

router = APIRouter(
    prefix="/assistant",
    tags=["asistente"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
)

MAX_TABLES = 30


class TableRef(BaseModel):
    schema_name: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)


class SqlAssistRequest(BaseModel):
    connection_id: int
    prompt: str = Field(min_length=3, max_length=4000, description="Qué debe obtener la consulta.")
    tables: list[TableRef] = Field(
        min_length=1, max_length=MAX_TABLES, description="Tablas que se dan como contexto."
    )
    current_sql: str | None = Field(
        default=None, max_length=100_000, description="SQL actual, para modificarlo."
    )
    parameters: list[str] = Field(
        default_factory=list, max_length=100, description="Parámetros ya declarados."
    )


class SqlIssueOut(BaseModel):
    message: str
    line: int | None
    column: int | None


class SqlAssistResult(BaseModel):
    sql: str
    explanation: str
    valid: bool
    errors: list[SqlIssueOut]
    placeholders: list[str]
    unknown_tables: list[str] = Field(description="Tablas que no estaban en el contexto.")
    context_truncated: bool
    model: str
    truncated: bool = Field(description="La respuesta del LLM se cortó por el límite de tokens.")


class UnknownTableError(AppError):
    status_code = 422
    code = "unknown_table"


def _context_tables(
    request: Request, db: SessionDep, settings: SettingsDep, body: SqlAssistRequest
) -> tuple[ServerEngine, list[SchemaTable]]:
    engine: ServerEngine | None = None
    by_schema: dict[str, dict[str, SchemaTable]] = {}
    for schema_name in dict.fromkeys(t.schema_name for t in body.tables):
        connection, listed = load_tables(request, db, settings, body.connection_id, schema_name)
        engine = ServerEngine(connection.server.engine)
        by_schema[schema_name] = {
            t.name.lower(): SchemaTable(
                schema=schema_name,
                name=t.name,
                kind=t.kind,
                comment=t.comment,
                columns=[SchemaColumn(c.name, c.type, c.nullable) for c in t.columns],
            )
            for t in listed.tables
        }
    tables = []
    for ref in dict.fromkeys((t.schema_name, t.name) for t in body.tables):
        table = by_schema[ref[0]].get(ref[1].lower())
        if table is None:
            raise UnknownTableError(
                f"La tabla «{ref[0]}.{ref[1]}» no existe", detail={"table": f"{ref[0]}.{ref[1]}"}
            )
        tables.append(table)
    assert engine is not None  # noqa: S101 (hay al menos una tabla)
    return engine, tables


@router.post(
    "/sql",
    response_model=SqlAssistResult,
    summary="Proponer una consulta SQL a partir de una petición",
    description=(
        "Envía al LLM la estructura de las tablas elegidas (nunca datos) y la petición, y "
        "devuelve el SQL propuesto validado y una explicación. No se ejecuta ni se guarda."
    ),
)
def assist_sql(  # noqa: PLR0917 (cuerpo y dependencias)
    request: Request,
    body: SqlAssistRequest,
    db: SessionDep,
    settings: SettingsDep,
    client: LlmClientDep,
    audit: AuditDep,
    principal: ConnectionsReader,
) -> SqlAssistResult:
    if not client.available(LlmUseCase.SQL):
        raise LlmDisabledError("El asistente de consultas no está activado.")
    engine, tables = _context_tables(request, db, settings, body)
    context = describe_schema(tables)
    reply = ask(
        client,
        audit,
        principal.user,
        sql_messages(
            engine,
            context,
            body.prompt,
            current_sql=body.current_sql,
            parameters=body.parameters,
        ),
        use_case=LlmUseCase.SQL,
        json_mode=True,
        object_type=AuditObjectType.CONNECTION,
        object_id=body.connection_id,
        detail={"tables": len(tables)},
    )
    sql, explanation = parse_reply(reply.content)
    proposal = check_proposal(sql, explanation, engine, tables)
    return SqlAssistResult(
        sql=proposal.sql,
        explanation=proposal.explanation,
        valid=proposal.valid,
        errors=[
            SqlIssueOut(message=e.message, line=e.line, column=e.column) for e in proposal.errors
        ],
        placeholders=proposal.placeholders,
        unknown_tables=proposal.unknown_tables,
        context_truncated=context.truncated,
        model=reply.model,
        truncated=reply.truncated,
    )
