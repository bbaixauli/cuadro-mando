"""Snapshots en Parquet sobre almacenamiento local y S3 compatible, leídos con DuckDB."""

from __future__ import annotations

import datetime as dt
import decimal
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from cuadro_mando.config import DatasetsSettings, StorageSettings
from cuadro_mando.connectors.query import QueryLimits, QueryStream
from cuadro_mando.connectors.types import Column
from cuadro_mando.datasets.query import DatasetQuery, run
from cuadro_mando.datasets.snapshots import unique_names, write_parquet
from cuadro_mando.datasets.storage import Storage, storage_from_settings
from cuadro_mando.db.models import ServerEngine
from tests.support.containers import S3Params

FILAS = [
    (i, f"fila {i}", decimal.Decimal(i) / 4, dt.date(2026, 1, 1 + i % 28)) for i in range(2500)
]


class _Cursor:
    """Cursor DB-API mínimo que entrega las filas por lotes."""

    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = rows
        self.closed = False

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        chunk, self.rows = self.rows[:size], self.rows[size:]
        return chunk

    def close(self) -> None:
        self.closed = True


def _stream(rows: list[tuple[Any, ...]], **limits: Any) -> QueryStream:
    columns = [
        Column("id", "int8", pa.int64()),
        Column("nombre", "text", pa.string()),
        Column("importe", "numeric(10,2)", pa.decimal128(10, 2)),
        Column("ID", "date", pa.date32()),  # se repite el nombre (sin distinguir mayúsculas)
    ]
    return QueryStream(
        engine=ServerEngine.POSTGRESQL,
        cursor=_Cursor(rows),
        limits=QueryLimits(batch_size=1000, **limits),
        columns=columns,
        _types=[c.arrow_type for c in columns],
    )


@pytest.fixture(params=["local", "s3"])
def storage(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Storage]:
    if request.param == "local":
        yield storage_from_settings(StorageSettings(path=tmp_path / "datasets"))
        return
    s3: S3Params = request.getfixturevalue("s3_server")
    yield storage_from_settings(
        StorageSettings.model_validate(
            {
                "backend": "s3",
                "s3_bucket": s3.bucket,
                "s3_prefix": f"pruebas/{tmp_path.name}",
                "s3_endpoint": s3.endpoint,
                "s3_scheme": s3.scheme,
                "s3_region": "us-east-1",
                "s3_access_key": s3.access_key,
                "s3_secret_key": s3.secret_key,
            }
        )
    )


def test_escribe_por_lotes_y_consulta_con_duckdb(storage: Storage) -> None:
    resultado = write_parquet(
        storage, "datasets/1/snapshots/1.parquet", _stream(FILAS), row_group_size=1000
    )

    assert resultado.rows == 2500
    assert not resultado.truncated
    assert resultado.size_bytes > 0
    assert [c["name"] for c in resultado.columns] == ["id", "nombre", "importe", "ID_2"]
    assert [c["type"] for c in resultado.columns] == ["integer", "string", "decimal", "date"]

    datos = run(
        storage.dataset("datasets/1/snapshots/1.parquet"),
        DatasetQuery.model_validate(
            {
                "filters": [{"column": "id", "op": "lt", "value": 100}],
                "aggregates": [
                    {"func": "sum", "column": "importe", "alias": "total"},
                    {"func": "count"},
                ],
            }
        ),
        DatasetsSettings(),
    )
    assert datos.rows == [[str(decimal.Decimal(sum(range(100))) / 4) + "0", 100]]


def test_limite_de_filas_y_resultado_vacio(storage: Storage) -> None:
    cortado = write_parquet(storage, "a.parquet", _stream(FILAS, max_rows=1500))
    vacio = write_parquet(storage, "b.parquet", _stream([]))

    assert (cortado.rows, cortado.truncated) == (1500, True)
    assert storage.dataset("a.parquet").count_rows() == 1500
    assert vacio.rows == 0
    assert storage.dataset("b.parquet").schema.names == ["id", "nombre", "importe", "ID_2"]


def test_si_falla_no_queda_el_fichero(storage: Storage) -> None:
    filas = [*FILAS[:1500], ("no es un entero", "x", decimal.Decimal(1), dt.date(2026, 1, 1))]
    with pytest.raises((pa.ArrowInvalid, pa.ArrowTypeError, TypeError, ValueError)):
        write_parquet(storage, "roto.parquet", _stream(filas))
    assert not storage.exists("roto.parquet")
    if storage.atomic_rename:
        assert list(Path(storage.root).glob("roto.parquet*")) == []


def test_nombres_unicos() -> None:
    assert unique_names(["a", "A", "a", "", "a_2"]) == ["a", "A_2", "a_3", "columna", "a_2_2"]
