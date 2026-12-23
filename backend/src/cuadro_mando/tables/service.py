"""Operaciones sobre tablas internas: filas, importación y publicación como dataset.

Cada cambio se hace en la transacción de la petición y termina con ``publish``, que escribe un
snapshot Parquet con todas las filas y lo marca como actual. Las tablas internas son pequeñas
(catálogos, mapeos), así que se reescriben enteras.
"""

from __future__ import annotations

import csv
import io
import json
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import structlog
from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from cuadro_mando.datasets.retention import RetentionPolicy
from cuadro_mando.datasets.snapshots import new_snapshot, prune, snapshot_path
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import (
    Dataset,
    DatasetExport,
    DatasetKind,
    DatasetSnapshot,
    InternalTable,
    InternalTableRow,
    SnapshotStatus,
)
from cuadro_mando.db.types import utcnow
from cuadro_mando.queries.service import column_type
from cuadro_mando.tables.schema import (
    RowError,
    TableDefinition,
    arrow_value,
    row_key,
    validate_row,
)

log = structlog.get_logger(__name__)

KEEP_SNAPSHOTS = 2
MAX_REPORTED_ERRORS = 100


def definition(table: InternalTable) -> TableDefinition:
    return TableDefinition.model_validate(
        {"columns": table.columns, "key_columns": table.key_columns}
    )


def dataset_for_table(db: Session, table: InternalTable) -> Dataset:
    dataset = db.scalar(select(Dataset).where(Dataset.table_id == table.id))
    if dataset is None:
        dataset = Dataset(kind=DatasetKind.TABLE, name=table.name, table=table)
        db.add(dataset)
        db.flush()
    elif dataset.name != table.name:
        dataset.name = table.name
    return dataset


def row_count(db: Session, table: InternalTable) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(InternalTableRow)
            .where(InternalTableRow.table_id == table.id)
        )
        or 0
    )


def publish(db: Session, storage: Storage, table: InternalTable, actor: str | None) -> Dataset:
    """Escribe todas las filas en un snapshot nuevo del dataset de la tabla y lo hace actual."""
    start = time.perf_counter()
    spec = definition(table)
    dataset = dataset_for_table(db, table)
    snapshot = new_snapshot(dataset, "edit", actor, status=SnapshotStatus.SUCCESS)
    db.add(snapshot)
    db.flush()
    rows = db.scalars(
        select(InternalTableRow.data)
        .where(InternalTableRow.table_id == table.id)
        .order_by(InternalTableRow.id)
    ).all()
    schema = spec.arrow_schema()
    arrays = [
        pa.array([arrow_value(c.type, r.get(c.name)) for r in rows], type=schema.field(c.name).type)
        for c in spec.columns
    ]
    path = snapshot_path(dataset.id, snapshot.id)
    temp = storage.temp_path(path)
    sink = storage.open_output(temp)
    try:
        pq.write_table(pa.Table.from_arrays(arrays, schema=schema), sink, compression="zstd")
        sink.close()
        storage.commit(temp, path)
    except BaseException:
        sink.close()
        storage.delete(temp)
        raise
    snapshot.path = path
    snapshot.row_count = len(rows)
    snapshot.size_bytes = storage.size(path)
    snapshot.columns = [
        {"name": f.name, "type": column_type(f.type), "source_type": c.type.value}
        for f, c in zip(schema, spec.columns, strict=True)
    ]
    snapshot.finished_at = utcnow()
    snapshot.duration_ms = round((time.perf_counter() - start) * 1000)
    dataset.current_snapshot_id = snapshot.id
    table.updated_at = utcnow()
    db.flush()
    prune(db, storage, dataset, RetentionPolicy(last=KEEP_SNAPSHOTS))
    log.info("tabla_publicada", tabla=table.id, filas=len(rows))
    return dataset


def delete_files(db: Session, storage: Storage, table: InternalTable) -> None:
    """Borra los ficheros de snapshots y exportaciones de la tabla (las filas caen en cascada)."""
    dataset_id = db.scalar(select(Dataset.id).where(Dataset.table_id == table.id))
    if dataset_id is None:
        return
    for model in (DatasetSnapshot, DatasetExport):
        for path in db.scalars(select(model.path).where(model.dataset_id == dataset_id)):
            if path:
                storage.delete(path)


# --- Cambios de filas --------------------------------------------------------------------------


class TableDataError(ValueError):
    """Cambio no aplicable: los mensajes se devuelven al usuario (``errors``: por fila)."""

    def __init__(self, message: str, errors: list[dict[str, Any]] | None = None) -> None:
        self.errors = errors or []
        super().__init__(message)


def _check_key_free(db: Session, table: InternalTable, key: str, row_id: int | None) -> None:
    stmt = select(InternalTableRow.id).where(
        InternalTableRow.table_id == table.id, InternalTableRow.row_key == key
    )
    existing = db.scalar(stmt)
    if existing is not None and existing != row_id:
        raise TableDataError("Ya existe una fila con esa clave")


def _validate(spec: TableDefinition, values: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    try:
        data = validate_row(spec, values)
        return data, row_key(spec, data)
    except RowError as exc:
        raise TableDataError(str(exc)) from exc


def add_row(
    db: Session, table: InternalTable, values: Mapping[str, Any], max_rows: int
) -> InternalTableRow:
    data, key = _validate(definition(table), values)
    _check_key_free(db, table, key, None)
    if row_count(db, table) >= max_rows:
        raise TableDataError(f"La tabla ya tiene el máximo de {max_rows} filas")
    row = InternalTableRow(table_id=table.id, row_key=key, data=data)
    db.add(row)
    db.flush()
    return row


def update_row(
    db: Session, table: InternalTable, row: InternalTableRow, values: Mapping[str, Any]
) -> None:
    data, key = _validate(definition(table), values)
    _check_key_free(db, table, key, row.id)
    row.data = data
    row.row_key = key
    db.flush()


def redefine(db: Session, table: InternalTable, spec: TableDefinition) -> None:
    """Cambia la definición convirtiendo las filas existentes (se pierden las columnas quitadas).

    Si alguna fila no encaja en la nueva definición (tipo, obligatoria o clave repetida), no se
    cambia nada y se informa de las filas afectadas.
    """
    old = definition(table)
    renamed = {c.name.lower(): c.name for c in spec.columns}
    errors: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    updates: list[tuple[InternalTableRow, dict[str, Any], str]] = []
    rows = db.scalars(
        select(InternalTableRow)
        .where(InternalTableRow.table_id == table.id)
        .order_by(InternalTableRow.id)
    ).all()
    for n, row in enumerate(rows, start=1):
        values = {
            renamed[name.lower()]: value
            for name, value in row.data.items()
            if name.lower() in renamed and old.column(name) is not None
        }
        try:
            data = validate_row(spec, values)
            key = row_key(spec, data)
        except RowError as exc:
            _report(errors, n, str(exc))
            continue
        if key in seen:
            _report(errors, n, f"clave repetida (igual que la fila {seen[key]})")
            continue
        seen[key] = n
        updates.append((row, data, key))
    if errors:
        raise TableDataError("Hay filas que no encajan en la nueva definición", errors)
    table.columns = [c.model_dump(mode="json") for c in spec.columns]
    table.key_columns = list(spec.key_columns)
    # Primero claves temporales: el cambio de clave podría chocar con el índice único a medias.
    for row, _, _ in updates:
        row.row_key = f"~{row.id}"
    db.flush()
    for row, data, key in updates:
        row.data = data
        row.row_key = key
    db.flush()


def _report(errors: list[dict[str, Any]], row: int, message: str) -> None:
    if len(errors) < MAX_REPORTED_ERRORS:
        errors.append({"row": row, "message": message})


# --- Importación -------------------------------------------------------------------------------


class ImportMode(StrEnum):
    REPLACE = "replace"
    """Sustituye todas las filas por las del fichero."""
    APPEND = "append"
    """Añade las filas; una clave que ya existe es un error."""
    UPSERT = "upsert"
    """Añade las nuevas y actualiza las que ya existen (por clave)."""


@dataclass
class ImportResult:
    inserted: int = 0
    updated: int = 0
    deleted: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)


class FileFormatError(TableDataError):
    pass


def read_file(
    content: bytes, filename: str, spec: TableDefinition
) -> list[tuple[int, dict[str, Any]]]:
    """Filas del fichero (número de línea, valores por columna). La cabecera son los nombres o
    las etiquetas de las columnas."""
    lower = filename.lower()
    if lower.endswith(".json"):
        return read_json(content)
    if lower.endswith((".xlsx", ".xlsm")):
        header, body = _read_xlsx(content)
    elif lower.endswith((".csv", ".txt", ".tsv")):
        header, body = _read_csv(content)
    else:
        raise FileFormatError("Formato no admitido: usa CSV, Excel (.xlsx) o JSON")
    names = _map_header(header, spec)
    result = []
    for line, cells in body:
        if all(c is None or (isinstance(c, str) and not c.strip()) for c in cells):
            continue  # filas vacías
        result.append((line, {names[i]: cells[i] if i < len(cells) else None for i in names}))
    return result


def read_json(content: bytes) -> list[tuple[int, dict[str, Any]]]:
    """Filas de un JSON: una lista de objetos (o ``{"rows": [...]}``), numeradas desde 1."""
    try:
        data = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise FileFormatError("No es un JSON válido") from exc
    if isinstance(data, dict) and isinstance(data.get("rows"), list):
        data = data["rows"]
    if not isinstance(data, list):
        raise FileFormatError("El JSON debe ser una lista de objetos (una por fila)")
    return numbered(data)


def numbered(rows: Sequence[Any]) -> list[tuple[int, dict[str, Any]]]:
    """Filas numeradas desde 1; un elemento que no es un objeto es un error de esa fila."""
    bad = [i for i, r in enumerate(rows, start=1) if not isinstance(r, dict)]
    if bad:
        raise TableDataError(
            "Cada fila debe ser un objeto con los valores por columna",
            [{"row": i, "message": "no es un objeto"} for i in bad[:MAX_REPORTED_ERRORS]],
        )
    return list(enumerate(rows, start=1))


def _map_header(header: Sequence[Any], spec: TableDefinition) -> dict[int, str]:
    lookup: dict[str, str] = {}
    for c in spec.columns:
        lookup[c.name.lower()] = c.name
        if c.label:
            lookup.setdefault(c.label.strip().lower(), c.name)
    names: dict[int, str] = {}
    unknown = []
    for i, cell in enumerate(header):
        text = str(cell).strip() if cell is not None else ""
        if not text:
            continue
        name = lookup.get(text.lower())
        if name is None:
            unknown.append(text)
        elif name in names.values():
            raise FileFormatError(f"La columna {text} está repetida en la cabecera")
        else:
            names[i] = name
    if unknown:
        raise FileFormatError(f"Columnas desconocidas en la cabecera: {', '.join(unknown)}")
    if not names:
        raise FileFormatError("El fichero no tiene cabecera con las columnas de la tabla")
    return names


def _read_csv(content: bytes) -> tuple[list[Any], list[tuple[int, list[Any]]]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")
    sample = text[:8192]
    try:
        dialect: Any = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = list(reader)
    if not rows:
        raise FileFormatError("El fichero está vacío")
    return rows[0], [(i, r) for i, r in enumerate(rows[1:], start=2)]


def _read_xlsx(content: bytes) -> tuple[list[Any], list[tuple[int, list[Any]]]]:
    from openpyxl import load_workbook  # noqa: PLC0415 (solo al importar Excel)

    try:
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise FileFormatError("No es un fichero Excel válido") from exc
    try:
        sheet = book.worksheets[0]
        rows = [list(r) for r in sheet.iter_rows(values_only=True)]
    finally:
        book.close()
    if not rows:
        raise FileFormatError("El fichero está vacío")
    return rows[0], [(i, r) for i, r in enumerate(rows[1:], start=2)]


def _incoming(
    spec: TableDefinition,
    rows: Iterable[tuple[int, Mapping[str, Any]]],
    errors: list[dict[str, Any]],
) -> dict[str, tuple[int, dict[str, Any]]]:
    """Filas válidas por clave (con su línea); los problemas van a ``errors``."""
    incoming: dict[str, tuple[int, dict[str, Any]]] = {}
    for line, values in rows:
        try:
            data = validate_row(spec, values)
            key = row_key(spec, data)
        except RowError as exc:
            _report(errors, line, str(exc))
            continue
        if key in incoming:
            _report(errors, line, f"clave repetida (igual que la fila {incoming[key][0]})")
            continue
        incoming[key] = (line, data)
    return incoming


def import_rows(
    db: Session,
    table: InternalTable,
    rows: Iterable[tuple[int, Mapping[str, Any]]],
    mode: ImportMode,
    max_rows: int,
) -> ImportResult:
    """Aplica las filas de una importación. Todo o nada: con algún error, ``TableDataError`` con
    los errores por fila y sin cambios."""
    result = ImportResult()
    incoming = _incoming(definition(table), rows, result.errors)
    existing: set[str] = set()
    if mode != ImportMode.REPLACE:
        existing = set(
            db.scalars(
                select(InternalTableRow.row_key).where(InternalTableRow.table_id == table.id)
            )
        )
    if mode == ImportMode.APPEND:
        for key, (line, _) in incoming.items():
            if key in existing:
                _report(result.errors, line, "ya existe una fila con esa clave")
    new_keys = [k for k in incoming if k not in existing]
    total = len(incoming) if mode == ImportMode.REPLACE else len(existing) + len(new_keys)
    if not result.errors and total > max_rows:
        raise TableDataError(f"La tabla tendría {total} filas: el máximo es {max_rows}")
    if result.errors:
        raise TableDataError("El fichero tiene errores: no se ha importado nada", result.errors)

    if mode == ImportMode.REPLACE:
        result.deleted = row_count(db, table)
        db.execute(delete(InternalTableRow).where(InternalTableRow.table_id == table.id))
        db.flush()
    elif any(k in existing for k in incoming):
        # Se recorre la tabla (sin IN con miles de ids, que Oracle limita a 1000).
        for row in db.scalars(
            select(InternalTableRow).where(InternalTableRow.table_id == table.id)
        ):
            if row.row_key in incoming:
                row.data = incoming[row.row_key][1]
                result.updated += 1
    keys = list(incoming) if mode == ImportMode.REPLACE else new_keys
    if keys:
        db.execute(
            insert(InternalTableRow),
            [{"table_id": table.id, "row_key": k, "data": incoming[k][1]} for k in keys],
        )
    result.inserted = len(keys)
    db.flush()
    return result
