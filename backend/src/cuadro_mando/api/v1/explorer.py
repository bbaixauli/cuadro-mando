"""Explorador de esquemas de una conexión (para el editor SQL y el asistente).

Lo usan quienes crean consultas o gestionan conexiones. Los resultados se guardan en caché
(``CM_CONNECTIONS__SCHEMA_CACHE_SECONDS``); ``refresh=true`` vuelve a leerlos de la fuente.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import AppError, ErrorResponse, NotFoundError
from cuadro_mando.api.v1.connections import ConnectionsReader
from cuadro_mando.config import Settings
from cuadro_mando.connections import RestPool, pool_for
from cuadro_mando.connectors.errors import ConnectionInactiveError, RestSourceError, SourceError
from cuadro_mando.connectors.introspect import list_schemas, list_tables
from cuadro_mando.connectors.pool import fingerprint
from cuadro_mando.db.models import DbConnection, ServerEngine
from cuadro_mando.schema_cache import SchemaCache

router = APIRouter(
    prefix="/connections/{connection_id}",
    tags=["explorador"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
    },
)

Refresh = Annotated[bool, Query(description="Volver a leer de la fuente, sin caché.")]


class SchemaList(BaseModel):
    schemas: list[str]
    default_schema: str | None
    engine: ServerEngine
    cached_at: dt.datetime


class ColumnOut(BaseModel):
    name: str
    type: str
    nullable: bool


class TableOut(BaseModel):
    name: str
    kind: str
    comment: str | None
    columns: list[ColumnOut]


class TableList(BaseModel):
    schema_name: str
    tables: list[TableOut]
    truncated: bool
    cached_at: dt.datetime


def _load(  # noqa: PLR0917 (petición, dependencias y qué se carga)
    request: Request,
    db: Session,
    settings: Settings,
    connection_id: int,
    what: str,
    loader: Callable[[Any, ServerEngine], Any],
    *,
    refresh: bool,
) -> tuple[DbConnection, Any, dt.datetime]:
    connection = db.get(DbConnection, connection_id)
    if connection is None:
        raise NotFoundError("La conexión no existe")
    if not connection.is_active:
        raise ConnectionInactiveError
    pool = pool_for(
        request.app.state.pools, request.app.state.secret_box, connection, settings.connections
    )
    if isinstance(pool, RestPool):
        raise RestSourceError
    cache: SchemaCache = request.app.state.schema_cache
    # La huella cambia con el servidor o la credencial: nada de la configuración anterior.
    key = f"{connection.id}:{fingerprint(pool.params)[:16]}:{what}"

    def read_source() -> Any:
        try:
            with pool.connection() as conn:
                return loader(conn, pool.params.engine)
        except AppError:
            raise
        except Exception as exc:
            raise SourceError(exc) from exc

    data, cached_at = cache.get_or_load(key, read_source, refresh=refresh)
    return connection, data, cached_at


@router.get("/schemas", response_model=SchemaList, summary="Esquemas de la conexión")
def get_schemas(
    request: Request,
    connection_id: int,
    db: SessionDep,
    settings: SettingsDep,
    _: ConnectionsReader,
    refresh: Refresh = False,
) -> SchemaList:
    connection, schemas, cached_at = _load(
        request, db, settings, connection_id, "schemas", list_schemas, refresh=refresh
    )
    return SchemaList(
        schemas=schemas,
        default_schema=connection.default_schema,
        engine=ServerEngine(connection.server.engine),
        cached_at=cached_at,
    )


@router.get(
    "/schemas/{schema_name}/tables",
    response_model=TableList,
    summary="Tablas, vistas y columnas de un esquema",
)
def get_tables(  # noqa: PLR0917 (parámetros de ruta, consulta y dependencias)
    request: Request,
    connection_id: int,
    schema_name: Annotated[str, Path(min_length=1, max_length=128)],
    db: SessionDep,
    settings: SettingsDep,
    _: ConnectionsReader,
    refresh: Refresh = False,
) -> TableList:
    _connection, tables = load_tables(
        request, db, settings, connection_id, schema_name, refresh=refresh
    )
    return tables


def load_tables(
    request: Request,
    db: Session,
    settings: Settings,
    connection_id: int,
    schema_name: str,
    *,
    refresh: bool = False,
) -> tuple[DbConnection, TableList]:
    """Tablas de un esquema (de la caché si está), también para el asistente de consultas."""

    def loader(conn: Any, engine: ServerEngine) -> dict[str, Any]:
        contents = list_tables(conn, engine, schema_name)
        return {"tables": [asdict(t) for t in contents.tables], "truncated": contents.truncated}

    connection, data, cached_at = _load(
        request, db, settings, connection_id, f"tables:{schema_name}", loader, refresh=refresh
    )
    return connection, TableList(
        schema_name=schema_name,
        tables=[TableOut.model_validate(t) for t in data["tables"]],
        truncated=data["truncated"],
        cached_at=cached_at,
    )
