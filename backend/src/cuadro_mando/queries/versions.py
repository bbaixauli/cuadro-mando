"""Versiones de la definición de las consultas.

Cada vez que se guarda un cambio en lo que define el resultado (nombre, descripción, conexión, SQL,
parámetros o columnas) se crea una versión nueva con una copia completa. El número de la versión
actual está en ``SavedQuery.version``, y cada snapshot guarda con qué versión se obtuvo. Cambiar
solo la ejecución bajo demanda no crea versión.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.db.models import SavedQuery, SavedQueryVersion

VERSIONED_FIELDS = ("name", "description", "connection_id", "sql", "parameters", "columns")
"""Campos de la definición que forman parte de cada versión."""


def definition(query: SavedQuery) -> dict[str, Any]:
    """Definición actual de la consulta, con las claves de ``VERSIONED_FIELDS``."""
    return {
        "name": query.name,
        "description": query.description,
        "connection_id": query.connection_id,
        "sql": query.sql_text,
        "parameters": query.parameters,
        "columns": query.columns,
    }


def version_definition(version: SavedQueryVersion) -> dict[str, Any]:
    return {
        "name": version.name,
        "description": version.description,
        "connection_id": version.connection_id,
        "sql": version.sql_text,
        "parameters": version.parameters,
        "columns": version.columns,
    }


def changed_fields(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Campos de la definición que difieren entre dos versiones, en el orden de
    ``VERSIONED_FIELDS``."""
    return [f for f in VERSIONED_FIELDS if before.get(f) != after.get(f)]


def record(
    db: Session,
    query: SavedQuery,
    author: str | None,
    *,
    restored_from: int | None = None,
) -> SavedQueryVersion:
    """Guarda la definición actual de ``query`` como la versión ``query.version``."""
    db.flush()  # connection_id resuelto si se ha asignado la relación
    version = SavedQueryVersion(
        query_id=query.id,
        version=query.version,
        name=query.name,
        description=query.description,
        connection_id=query.connection_id,
        connection_name=query.connection.name,
        sql_text=query.sql_text,
        parameters=query.parameters,
        columns=query.columns,
        created_by=author,
        restored_from=restored_from,
    )
    db.add(version)
    db.flush()
    return version


def bump(
    db: Session,
    query: SavedQuery,
    before: dict[str, Any],
    author: str | None,
    *,
    restored_from: int | None = None,
) -> SavedQueryVersion | None:
    """Crea una versión nueva si la definición ha cambiado desde ``before``; si no, nada."""
    db.flush()
    if not changed_fields(before, definition(query)):
        return None
    query.version += 1
    return record(db, query, author, restored_from=restored_from)


def list_versions(db: Session, query: SavedQuery) -> list[SavedQueryVersion]:
    """Versiones de la consulta, la más reciente primero."""
    return list(
        db.scalars(
            select(SavedQueryVersion)
            .where(SavedQueryVersion.query_id == query.id)
            .order_by(SavedQueryVersion.version.desc())
        )
    )


def get_version(db: Session, query: SavedQuery, number: int) -> SavedQueryVersion | None:
    return db.scalar(
        select(SavedQueryVersion).where(
            SavedQueryVersion.query_id == query.id, SavedQueryVersion.version == number
        )
    )
