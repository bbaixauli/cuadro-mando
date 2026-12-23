"""Exportar un dataset: columnas con etiqueta y formato, escritura en el almacenamiento y
exportaciones asíncronas (las que prepara un worker) con caducidad."""

from __future__ import annotations

import datetime as dt
import os
import re
import tempfile
import unicodedata
from collections.abc import Iterable, Iterator

import pyarrow as pa
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.config import DatasetsSettings
from cuadro_mando.datasets.export import (
    ExportColumn,
    ExportFormat,
    ExportStats,
    iter_csv,
    iter_json,
    write_xlsx,
)
from cuadro_mando.datasets.query import DataPolicy, DatasetQuery, open_stream
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import Dataset, DatasetExport, DatasetSnapshot, SnapshotStatus
from cuadro_mando.db.types import utcnow
from cuadro_mando.queries.params import ColumnType
from cuadro_mando.queries.service import column_type

log = structlog.get_logger(__name__)

COPY_CHUNK = 1024 * 1024


def export_columns(dataset: Dataset, schema: pa.Schema) -> list[ExportColumn]:
    """Columnas del resultado con la etiqueta y el formato definidos en la consulta."""
    meta = {c["name"]: c for c in (dataset.query.columns if dataset.query else [])}
    return [
        ExportColumn(
            name=f.name,
            type=ColumnType(column_type(f.type)),
            label=meta.get(f.name, {}).get("label"),
            format=meta.get(f.name, {}).get("format"),
        )
        for f in schema
    ]


def file_name(name: str, fmt: ExportFormat, when: dt.datetime | None = None) -> str:
    """Nombre de fichero seguro: ``ventas-por-provincia-20261223-0930.csv``."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ascii_name).strip("-").lower()[:80] or "datos"
    stamp = (when or utcnow()).strftime("%Y%m%d-%H%M")
    return f"{slug}-{stamp}.{fmt.value}"


def iter_bytes(
    fmt: ExportFormat,
    columns: list[ExportColumn],
    batches: Iterable[pa.RecordBatch],
    stats: ExportStats,
    *,
    csv_delimiter: str = ",",
) -> Iterator[bytes]:
    """Bytes del fichero, por trozos. En Excel se escribe antes en un temporal local."""
    if fmt == ExportFormat.CSV:
        yield from iter_csv(columns, batches, delimiter=csv_delimiter, stats=stats)
    elif fmt == ExportFormat.JSON:
        yield from iter_json(columns, batches, stats=stats)
    else:
        fd, path = tempfile.mkstemp(prefix="cuadro-mando-", suffix=".xlsx")
        os.close(fd)
        try:
            write_xlsx(columns, batches, path, stats=stats)
            with open(path, "rb") as f:  # noqa: PTH123
                while chunk := f.read(COPY_CHUNK):
                    yield chunk
        finally:
            os.unlink(path)  # noqa: PTH108


def export_path(export_id: int, fmt: ExportFormat) -> str:
    return f"exports/{export_id}.{fmt.value}"


def run_export(
    db: Session, storage: Storage, export: DatasetExport, settings: DatasetsSettings
) -> None:
    """Prepara el fichero de una exportación asíncrona y la marca como lista (o fallida)."""
    export.status = SnapshotStatus.RUNNING
    db.commit()
    snapshot = db.get(DatasetSnapshot, export.snapshot_id) if export.snapshot_id else None
    fmt = ExportFormat(export.export_format)
    stats = ExportStats()
    path = export_path(export.id, fmt)
    try:
        if snapshot is None or snapshot.path is None:
            raise FileNotFoundError("El snapshot ya no existe")  # noqa: TRY301
        stream = open_stream(
            storage.dataset(snapshot.path),
            DatasetQuery.model_validate(export.spec),
            settings,
            max_rows=settings.export_max_rows,
            policy=DataPolicy.from_json(export.policy),
        )
        columns = export_columns(export.dataset, stream.schema)
        temp = storage.temp_path(path)
        sink = storage.open_output(temp)
        try:
            for chunk in iter_bytes(fmt, columns, stream.batches(), stats):
                sink.write(chunk)
            sink.close()
            storage.commit(temp, path)
        except BaseException:
            sink.close()
            storage.delete(temp)
            raise
    except Exception as exc:
        export.status = SnapshotStatus.FAILED
        export.error = str(exc)[:2000]
        log.warning("exportacion_fallida", exportacion=export.id, error=export.error)
    else:
        export.status = SnapshotStatus.SUCCESS
        export.path = path
        export.row_count = stats.rows
        export.truncated = stats.truncated or stats.rows >= settings.export_max_rows
        export.size_bytes = storage.size(path)
        log.info("exportacion", exportacion=export.id, filas=stats.rows)
    export.finished_at = utcnow()
    db.commit()


def purge_expired(db: Session, storage: Storage) -> int:
    """Borra las exportaciones caducadas y sus ficheros."""
    expired = list(db.scalars(select(DatasetExport).where(DatasetExport.expires_at < utcnow())))
    for export in expired:
        if export.path:
            storage.delete(export.path)
        db.delete(export)
    return len(expired)
