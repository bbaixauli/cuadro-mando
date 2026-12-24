"""Tablas internas: definición, filas e importación desde CSV/Excel.

Crear exige el permiso global ``tables.manage``; el resto, permisos sobre la tabla
(``ObjectType.TABLE``): ``view`` para leer sus filas, ``edit`` para cambiarlas o redefinirla. El
propietario los tiene todos. Cada cambio publica el dataset de la tabla (``/datasets/{id}``), que
se consulta, descarga y protege como cualquier otro.
"""

from __future__ import annotations

import datetime as dt
from http import HTTPStatus
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import (
    AppError,
    ConflictError,
    ErrorResponse,
    ForbiddenError,
    NotFoundError,
)
from cuadro_mando.api.v1.queries import OwnerRef
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.authz import accessible_object_ids, delete_object_grants, object_permissions
from cuadro_mando.auth.deps import require, require_object, require_scope
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Permission, Principal
from cuadro_mando.auth.tokens import TokenScope
from cuadro_mando.config import Settings
from cuadro_mando.datasets.combined import ensure_not_combined
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import Dataset, DatasetRowRule, InternalTable, InternalTableRow
from cuadro_mando.tables.schema import TableColumn, TableDefinition
from cuadro_mando.tables.service import (
    ImportMode,
    TableDataError,
    add_row,
    definition,
    delete_files,
    import_rows,
    numbered,
    publish,
    read_file,
    redefine,
    row_count,
    update_row,
)

log = structlog.get_logger(__name__)
router = APIRouter(
    prefix="/tables",
    tags=["tablas internas"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)

TableCreator = Annotated[Principal, require(Permission.TABLES_MANAGE)]
TableEditor = Annotated[
    Principal, require_object(ObjectType.TABLE, ObjectPermission.EDIT, "table_id")
]
TableReader = Annotated[Principal, require_scope(TokenScope.READ, TokenScope.UPLOAD)]
"""Sesión web o token con ámbito ``read`` o ``upload`` (para consultar la definición)."""
TableUploader = Annotated[Principal, require_scope(TokenScope.UPLOAD)]
"""Sesión web o token con ámbito ``upload``."""


class InvalidTableDataError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_table_data"


class TableIn(TableDefinition):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    description: Annotated[str, Field(max_length=1000)] | None = None


class TableSummary(BaseModel):
    id: int
    name: str
    description: str | None
    owner: OwnerRef | None
    row_count: int
    dataset_id: int | None
    updated_at: dt.datetime
    permissions: list[ObjectPermission]


class TableDetail(TableSummary):
    columns: list[TableColumn]
    key_columns: list[str]


class RowIn(BaseModel):
    values: dict[str, Any] = Field(description="Valores por nombre de columna.")


class RowOut(BaseModel):
    id: int
    values: dict[str, Any]


class RowsPage(BaseModel):
    items: list[RowOut]
    total: int
    offset: int
    limit: int


class ImportOut(BaseModel):
    inserted: int
    updated: int
    deleted: int


def _get(db: Session, table_id: int, *, lock: bool = False) -> InternalTable:
    """La tabla; con ``lock``, bloqueada hasta el final de la transacción (``FOR UPDATE``): los
    cambios en una misma tabla se aplican de uno en uno y cada snapshot ve un estado completo."""
    table = db.get(InternalTable, table_id, with_for_update=lock or None)
    if table is None:
        raise NotFoundError("La tabla no existe")
    return table


def _authorized(
    db: Session,
    principal: Principal,
    table_id: int,
    wanted: ObjectPermission,
    *,
    lock: bool = False,
) -> InternalTable:
    """Para los endpoints que aceptan tokens: 404 sin ningún permiso, 403 sin ``wanted``."""
    granted = object_permissions(db, principal, ObjectType.TABLE, table_id)
    if not granted:
        raise NotFoundError("La tabla no existe")
    if wanted not in granted:
        raise ForbiddenError("No tienes permiso para esta operación")
    return _get(db, table_id, lock=lock)


def _ensure_name_free(db: Session, name: str, exclude: int | None = None) -> None:
    stmt = select(InternalTable.id).where(func.lower(InternalTable.name) == name.lower())
    if exclude is not None:
        stmt = stmt.where(InternalTable.id != exclude)
    if db.scalar(stmt) is not None:
        raise ConflictError("Ya existe una tabla con ese nombre", code="name_taken")


def _summary_fields(
    db: Session, table: InternalTable, permissions: frozenset[ObjectPermission]
) -> dict[str, Any]:
    owner = table.owner
    return {
        "id": table.id,
        "name": table.name,
        "description": table.description,
        "owner": OwnerRef(id=owner.id, username=owner.username, display_name=owner.display_name)
        if owner
        else None,
        "row_count": row_count(db, table),
        "dataset_id": db.scalar(select(Dataset.id).where(Dataset.table_id == table.id)),
        "updated_at": table.updated_at,
        "permissions": sorted(permissions, key=list(ObjectPermission).index),
    }


def _detail(db: Session, principal: Principal, table: InternalTable) -> TableDetail:
    spec = definition(table)
    return TableDetail(
        **_summary_fields(db, table, object_permissions(db, principal, ObjectType.TABLE, table.id)),
        columns=spec.columns,
        key_columns=spec.key_columns,
    )


def _audit(
    audit: AuditDep,
    action: AuditAction,
    actor: Principal,
    table: InternalTable,
    detail: dict[str, Any] | None = None,
) -> None:
    audit(
        action,
        actor.user,
        object_type=AuditObjectType.TABLE,
        object_id=table.id,
        object_name=table.name,
        detail=detail,
    )


def _storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


def _size(n: int) -> str:
    return f"{n / (1024 * 1024):.0f} MiB" if n >= 1024 * 1024 else f"{n / 1024:.0f} KiB"


def _data_error(exc: TableDataError) -> InvalidTableDataError:
    return InvalidTableDataError(str(exc), detail={"errors": exc.errors} if exc.errors else None)


@router.get("", response_model=list[TableSummary], summary="Listar tablas internas")
def list_tables(db: SessionDep, principal: TableReader) -> list[TableSummary]:
    """Las tablas que el usuario puede ver."""
    stmt = select(InternalTable).order_by(func.lower(InternalTable.name))
    ids = accessible_object_ids(db, principal, ObjectType.TABLE, ObjectPermission.VIEW)
    if ids is not None:
        if not ids:
            return []
        stmt = stmt.where(InternalTable.id.in_(sorted(ids)))
    return [
        TableSummary(
            **_summary_fields(db, t, object_permissions(db, principal, ObjectType.TABLE, t.id))
        )
        for t in db.scalars(stmt)
    ]


@router.post(
    "",
    response_model=TableDetail,
    status_code=HTTPStatus.CREATED,
    summary="Crear una tabla interna",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def create_table(
    request: Request, body: TableIn, db: SessionDep, actor: TableCreator, audit: AuditDep
) -> TableDetail:
    _ensure_name_free(db, body.name)
    table = InternalTable(
        name=body.name,
        description=body.description,
        columns=[c.model_dump(mode="json") for c in body.columns],
        key_columns=list(body.key_columns),
        owner=actor.user,
    )
    db.add(table)
    db.flush()
    publish(db, _storage(request), table, actor.username)
    _audit(audit, AuditAction.TABLE_CREATE, actor, table, {"columns": len(body.columns)})
    log.info("tabla_creada", tabla=table.name, por=actor.username)
    return _detail(db, actor, table)


@router.get("/{table_id}", response_model=TableDetail, summary="Obtener una tabla interna")
def get_table(table_id: int, db: SessionDep, principal: TableReader) -> TableDetail:
    return _detail(db, principal, _authorized(db, principal, table_id, ObjectPermission.VIEW))


@router.put(
    "/{table_id}",
    response_model=TableDetail,
    summary="Modificar una tabla interna",
    description="Sustituye nombre, descripción y definición. Las filas existentes se convierten "
    "a la nueva definición (las columnas quitadas se pierden); si alguna no encaja, no se cambia "
    "nada y `detail.errors` indica las filas.",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def update_table(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    table_id: int,
    body: TableIn,
    db: SessionDep,
    actor: TableEditor,
    audit: AuditDep,
) -> TableDetail:
    table = _get(db, table_id, lock=True)
    _ensure_name_free(db, body.name, exclude=table.id)
    spec = TableDefinition(columns=body.columns, key_columns=body.key_columns)
    _ensure_rules_keep_columns(db, table, spec)
    try:
        redefine(db, table, spec)
    except TableDataError as exc:
        raise _data_error(exc) from exc
    table.name = body.name
    table.description = body.description
    publish(db, _storage(request), table, actor.username)
    _audit(audit, AuditAction.TABLE_UPDATE, actor, table, {"columns": len(body.columns)})
    return _detail(db, actor, table)


def _ensure_rules_keep_columns(db: Session, table: InternalTable, spec: TableDefinition) -> None:
    """Una regla de fila que usa la tabla de mapeo no puede quedarse sin sus columnas."""
    names = {c.name for c in spec.columns}
    for rule in db.scalars(select(DatasetRowRule).where(DatasetRowRule.table_id == table.id)):
        for column in (rule.table_match_column, rule.table_value_column):
            if column not in names:
                raise ConflictError(
                    f"La columna {column} la usa una regla de seguridad de fila",
                    code="table_in_use",
                )


@router.delete(
    "/{table_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar una tabla interna",
    responses={409: {"model": ErrorResponse}},
)
def delete_table(
    request: Request, table_id: int, db: SessionDep, actor: TableEditor, audit: AuditDep
) -> None:
    table = _get(db, table_id, lock=True)
    in_use = db.scalar(select(func.count()).where(DatasetRowRule.table_id == table.id))
    if in_use:
        raise ConflictError(
            "La tabla la usan reglas de seguridad de fila: quítalas antes de borrarla",
            code="table_in_use",
        )
    dataset_id = db.scalar(select(Dataset.id).where(Dataset.table_id == table.id))
    ensure_not_combined(db, dataset_id)
    _audit(audit, AuditAction.TABLE_DELETE, actor, table)
    if dataset_id is not None:
        delete_object_grants(db, ObjectType.DATASET, dataset_id)
    delete_object_grants(db, ObjectType.TABLE, table.id)
    delete_files(db, _storage(request), table)
    db.delete(table)
    log.info("tabla_borrada", tabla=table.name, por=actor.username)


# --- Filas -------------------------------------------------------------------------------------


@router.get(
    "/{table_id}/rows",
    response_model=RowsPage,
    summary="Filas de una tabla interna",
    description="En orden de alta. `q` busca el texto en cualquier columna.",
)
def list_rows(  # noqa: PLR0917 (ruta, filtros y dependencias)
    table_id: int,
    db: SessionDep,
    principal: TableReader,
    q: Annotated[str | None, Query(max_length=200)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> RowsPage:
    table = _authorized(db, principal, table_id, ObjectPermission.VIEW)
    stmt = (
        select(InternalTableRow)
        .where(InternalTableRow.table_id == table.id)
        .order_by(InternalTableRow.id)
    )
    if q:
        needle = q.casefold()
        matches = [
            r
            for r in db.scalars(stmt)
            if any(v is not None and needle in str(v).casefold() for v in r.data.values())
        ]
        page, total = matches[offset : offset + limit], len(matches)
    else:
        page = list(db.scalars(stmt.offset(offset).limit(limit)))
        total = row_count(db, table)
    return RowsPage(
        items=[RowOut(id=r.id, values=r.data) for r in page],
        total=total,
        offset=offset,
        limit=limit,
    )


def _row(db: Session, table: InternalTable, row_id: int) -> InternalTableRow:
    row = db.get(InternalTableRow, row_id)
    if row is None or row.table_id != table.id:
        raise NotFoundError("La fila no existe")
    return row


@router.post(
    "/{table_id}/rows",
    response_model=RowOut,
    status_code=HTTPStatus.CREATED,
    summary="Añadir una fila",
    responses={422: {"model": ErrorResponse}},
)
def create_row(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    table_id: int,
    body: RowIn,
    db: SessionDep,
    settings: SettingsDep,
    actor: TableEditor,
    audit: AuditDep,
) -> RowOut:
    table = _get(db, table_id, lock=True)
    try:
        row = add_row(db, table, body.values, settings.tables.max_rows)
    except TableDataError as exc:
        raise _data_error(exc) from exc
    publish(db, _storage(request), table, actor.username)
    _audit(audit, AuditAction.TABLE_ROWS, actor, table, {"op": "insert", "key": row.row_key})
    return RowOut(id=row.id, values=row.data)


@router.put(
    "/{table_id}/rows/{row_id}",
    response_model=RowOut,
    summary="Modificar una fila",
    responses={422: {"model": ErrorResponse}},
)
def put_row(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    table_id: int,
    row_id: int,
    body: RowIn,
    db: SessionDep,
    actor: TableEditor,
    audit: AuditDep,
) -> RowOut:
    table = _get(db, table_id, lock=True)
    row = _row(db, table, row_id)
    try:
        update_row(db, table, row, body.values)
    except TableDataError as exc:
        raise _data_error(exc) from exc
    publish(db, _storage(request), table, actor.username)
    _audit(audit, AuditAction.TABLE_ROWS, actor, table, {"op": "update", "key": row.row_key})
    return RowOut(id=row.id, values=row.data)


@router.delete(
    "/{table_id}/rows/{row_id}", status_code=HTTPStatus.NO_CONTENT, summary="Borrar una fila"
)
def delete_row(  # noqa: PLR0917 (petición, ruta y dependencias)
    request: Request,
    table_id: int,
    row_id: int,
    db: SessionDep,
    actor: TableEditor,
    audit: AuditDep,
) -> None:
    table = _get(db, table_id, lock=True)
    row = _row(db, table, row_id)
    key = row.row_key
    db.delete(row)
    db.flush()
    publish(db, _storage(request), table, actor.username)
    _audit(audit, AuditAction.TABLE_ROWS, actor, table, {"op": "delete", "key": key})


def _too_large(limit: int) -> AppError:
    return AppError(
        f"Los datos superan el máximo de {_size(limit)}",
        code="file_too_large",
        status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
    )


def _apply(  # noqa: PLR0917 (petición, tabla, filas y contexto)
    request: Request,
    db: Session,
    settings: Settings,
    actor: Principal,
    audit: AuditDep,
    table: InternalTable,
    rows: list[tuple[int, dict[str, Any]]],
    mode: ImportMode,
    source: str | None,
) -> ImportOut:
    """Aplica una carga (todo o nada), publica el dataset y la audita."""
    try:
        result = import_rows(db, table, rows, mode, settings.tables.max_rows)
    except TableDataError as exc:
        raise _data_error(exc) from exc
    publish(db, _storage(request), table, actor.username)
    detail: dict[str, Any] = {
        "mode": mode.value,
        "file": source,
        "inserted": result.inserted,
        "updated": result.updated,
        "deleted": result.deleted,
    }
    token = getattr(request.state, "api_token", None)
    if token is not None:
        detail["token"] = token.prefix
    _audit(audit, AuditAction.TABLE_IMPORT, actor, table, detail)
    log.info("tabla_cargada", tabla=table.name, filas=result.inserted + result.updated)
    return ImportOut(inserted=result.inserted, updated=result.updated, deleted=result.deleted)


MODES_HELP = (
    "Modos: `replace` (sustituye todas las filas), `append` (añade; una clave existente es un "
    "error) y `upsert` (añade o actualiza por clave). Todo o nada: con algún error no se carga "
    "nada y `detail.errors` indica la fila y el problema. Acepta tokens de API con ámbito "
    "`upload` (y permiso `edit` sobre la tabla). Las cargas a una misma tabla se aplican de una "
    "en una."
)


@router.post(
    "/{table_id}/import",
    response_model=ImportOut,
    summary="Importar filas desde un fichero CSV, Excel o JSON",
    description="CSV y Excel: la primera fila son los nombres (o etiquetas) de las columnas. "
    "JSON: una lista de objetos. " + MODES_HELP,
    responses={413: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def import_table(  # noqa: PLR0917 (petición, ruta, formulario y dependencias)
    request: Request,
    table_id: int,
    file: Annotated[UploadFile, File(description="Fichero CSV, Excel (.xlsx) o JSON.")],
    db: SessionDep,
    settings: SettingsDep,
    actor: TableUploader,
    audit: AuditDep,
    mode: Annotated[ImportMode, Form()] = ImportMode.UPSERT,
) -> ImportOut:
    table = _authorized(db, actor, table_id, ObjectPermission.EDIT, lock=True)
    limit = settings.tables.import_max_bytes
    content = file.file.read(limit + 1)
    if len(content) > limit:
        raise _too_large(limit)
    try:
        rows = read_file(content, file.filename or "", definition(table))
    except TableDataError as exc:
        raise _data_error(exc) from exc
    return _apply(request, db, settings, actor, audit, table, rows, mode, file.filename)


class LoadIn(BaseModel):
    mode: ImportMode = ImportMode.APPEND
    rows: list[Any] = Field(
        description="Filas: objetos con los valores por nombre de columna.",
        examples=[[{"codigo": "V1", "nombre": "Valencia", "plazas": 12}]],
    )


def _check_size(request: Request, settings: SettingsDep) -> None:
    """Rechaza antes de leerlo un cuerpo mayor que el máximo (por su ``Content-Length``)."""
    length = request.headers.get("content-length", "")
    limit = settings.tables.import_max_bytes
    if length.isdigit() and int(length) > limit:
        raise _too_large(limit)


@router.post(
    "/{table_id}/load",
    response_model=ImportOut,
    summary="Cargar filas en JSON (API)",
    description="Para integraciones que envían los datos directamente. " + MODES_HELP,
    responses={413: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    dependencies=[Depends(_check_size)],
)
def load_table(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    table_id: int,
    body: LoadIn,
    db: SessionDep,
    settings: SettingsDep,
    actor: TableUploader,
    audit: AuditDep,
) -> ImportOut:
    table = _authorized(db, actor, table_id, ObjectPermission.EDIT, lock=True)
    try:
        rows = numbered(body.rows)
    except TableDataError as exc:
        raise _data_error(exc) from exc
    return _apply(request, db, settings, actor, audit, table, rows, body.mode, None)
