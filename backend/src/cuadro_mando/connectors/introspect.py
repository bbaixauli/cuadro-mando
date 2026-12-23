"""Introspección de la fuente: esquemas, tablas, vistas y columnas visibles para el usuario.

Solo devuelve lo que la credencial puede leer (privilegios de la propia BBDD) y omite los esquemas
del sistema.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from cuadro_mando.connectors import DbApiConnection
from cuadro_mando.db.models import ServerEngine

MAX_TABLES = 5000
"""Tablas como máximo por esquema (los esquemas enormes se marcan como truncados)."""


@dataclass(frozen=True, slots=True)
class ColumnInfo:
    name: str
    type: str
    nullable: bool


@dataclass(slots=True)
class TableInfo:
    name: str
    kind: str
    """``table`` o ``view``."""
    comment: str | None = None
    columns: list[ColumnInfo] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SchemaContents:
    tables: list[TableInfo]
    truncated: bool


_SCHEMAS = {
    ServerEngine.POSTGRESQL: """
        SELECT nspname FROM pg_namespace
        WHERE nspname !~ '^pg_' AND nspname <> 'information_schema'
          AND has_schema_privilege(oid, 'USAGE')
        ORDER BY nspname""",
    ServerEngine.MYSQL: """
        SELECT schema_name FROM information_schema.schemata
        WHERE schema_name NOT IN ('information_schema', 'mysql', 'performance_schema', 'sys')
        ORDER BY schema_name""",
    ServerEngine.ORACLE: """
        SELECT DISTINCT o.owner FROM all_objects o
        JOIN all_users u ON u.username = o.owner
        WHERE o.object_type IN ('TABLE', 'VIEW', 'MATERIALIZED VIEW')
          AND u.oracle_maintained = 'N'
        ORDER BY o.owner""",
}

# Columnas: tabla, tipo de objeto, comentario de la tabla, columna, tipo, admite nulos.
_COLUMNS = {
    ServerEngine.POSTGRESQL: """
        SELECT c.relname,
               CASE WHEN c.relkind IN ('v', 'm') THEN 'view' ELSE 'table' END,
               obj_description(c.oid, 'pg_class'),
               a.attname, format_type(a.atttypid, a.atttypmod), NOT a.attnotnull
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
        WHERE n.nspname = %(schema)s
          AND c.relkind IN ('r', 'v', 'm', 'p', 'f')
          AND NOT c.relispartition
          AND has_table_privilege(c.oid, 'SELECT')
        ORDER BY c.relname, a.attnum""",
    ServerEngine.MYSQL: """
        SELECT t.table_name,
               CASE WHEN t.table_type = 'VIEW' THEN 'view' ELSE 'table' END,
               NULLIF(t.table_comment, ''),
               c.column_name, c.column_type, c.is_nullable = 'YES'
        FROM information_schema.tables t
        JOIN information_schema.columns c
          ON c.table_schema = t.table_schema AND c.table_name = t.table_name
        WHERE t.table_schema = %(schema)s
        ORDER BY t.table_name, c.ordinal_position""",
    ServerEngine.ORACLE: """
        SELECT c.table_name,
               CASE WHEN v.view_name IS NOT NULL THEN 'view' ELSE 'table' END,
               tc.comments,
               c.column_name,
               c.data_type || CASE
                   WHEN c.data_type IN ('VARCHAR2', 'NVARCHAR2', 'CHAR', 'NCHAR', 'RAW')
                       THEN '(' || c.char_length || ')'
                   WHEN c.data_type = 'NUMBER' AND c.data_precision IS NOT NULL
                       THEN '(' || c.data_precision || ',' || c.data_scale || ')'
               END,
               CASE WHEN c.nullable = 'Y' THEN 1 ELSE 0 END
        FROM all_tab_columns c
        LEFT JOIN all_views v ON v.owner = c.owner AND v.view_name = c.table_name
        LEFT JOIN all_tab_comments tc ON tc.owner = c.owner AND tc.table_name = c.table_name
        WHERE c.owner = :schema AND c.table_name NOT LIKE 'BIN$%'
        ORDER BY c.table_name, c.column_id""",
}


def _fetchall(conn: DbApiConnection, sql: str, params: dict[str, Any] | None = None) -> list[Any]:
    cursor = conn.cursor()
    try:
        cursor.execute(sql, params or {})
        rows: list[Any] = cursor.fetchall()
        return rows
    finally:
        cursor.close()


def list_schemas(conn: DbApiConnection, engine: ServerEngine) -> list[str]:
    return [row[0] for row in _fetchall(conn, _SCHEMAS[engine])]


def list_tables(conn: DbApiConnection, engine: ServerEngine, schema: str) -> SchemaContents:
    """Tablas y vistas de ``schema`` con sus columnas, en orden."""
    return _group(_fetchall(conn, _COLUMNS[engine], {"schema": schema}))


def _group(rows: Sequence[Any]) -> SchemaContents:
    tables: list[TableInfo] = []
    truncated = False
    for table, kind, comment, column, data_type, nullable in rows:
        if not tables or tables[-1].name != table:
            if len(tables) >= MAX_TABLES:
                truncated = True
                break
            tables.append(TableInfo(name=table, kind=kind, comment=comment or None))
        tables[-1].columns.append(ColumnInfo(column, str(data_type), bool(nullable)))
    return SchemaContents(tables=tables, truncated=truncated)
