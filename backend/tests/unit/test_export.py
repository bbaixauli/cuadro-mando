"""Serializadores de exportación: CSV, JSON y Excel."""

from __future__ import annotations

import csv
import datetime as dt
import decimal
import io
import json
from pathlib import Path
from typing import Any

import openpyxl
import pyarrow as pa
import pytest

from cuadro_mando.datasets import export
from cuadro_mando.datasets.export import (
    ExportColumn,
    ExportFormat,
    ExportStats,
    excel_format,
    iter_csv,
    iter_json,
    write_xlsx,
)
from cuadro_mando.queries.params import ColumnType

COLUMNS = [
    ExportColumn("provincia", ColumnType.STRING, label="Provincia"),
    ExportColumn("importe", ColumnType.DECIMAL, label="Importe", format="currency:EUR"),
    ExportColumn("cuota", ColumnType.NUMBER, format="percent:1"),
    ExportColumn("fecha", ColumnType.DATE),
    ExportColumn("alta", ColumnType.DATETIME),
    ExportColumn("activo", ColumnType.BOOLEAN),
]


def _batches(rows: int = 3, size: int = 2) -> list[pa.RecordBatch]:
    data: dict[str, list[Any]] = {
        "provincia": ["Valencia", "=SUMA(A1)", None] * (rows // 3 + 1),
        "importe": [decimal.Decimal("1234.50"), None, decimal.Decimal("-3.25")] * (rows // 3 + 1),
        "cuota": [0.125, 1.0, None] * (rows // 3 + 1),
        "fecha": [dt.date(2026, 12, 1), None, dt.date(2026, 1, 31)] * (rows // 3 + 1),
        "alta": [dt.datetime(2026, 12, 1, 10, 30, tzinfo=dt.UTC), None, None] * (rows // 3 + 1),
        "activo": [True, False, None] * (rows // 3 + 1),
    }
    table = pa.table(
        {k: v[:rows] for k, v in data.items()},
        schema=pa.schema(
            [
                ("provincia", pa.string()),
                ("importe", pa.decimal128(10, 2)),
                ("cuota", pa.float64()),
                ("fecha", pa.date32()),
                ("alta", pa.timestamp("us", tz="UTC")),
                ("activo", pa.bool_()),
            ]
        ),
    )
    batches: list[pa.RecordBatch] = table.to_batches(max_chunksize=size)
    return batches


def test_csv_con_cabecera_bom_y_proteccion_de_formulas() -> None:
    stats = ExportStats()
    data = b"".join(iter_csv(COLUMNS, _batches(), stats=stats))

    assert data.startswith("\ufeff".encode())
    filas = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    assert filas[0] == ["Provincia", "Importe", "cuota", "fecha", "alta", "activo"]
    assert filas[1] == [
        "Valencia",
        "1234.50",
        "0.125",
        "2026-12-01",
        "2026-12-01T10:30:00+00:00",
        "true",
    ]
    assert filas[2][0] == "'=SUMA(A1)"  # no se ejecuta como fórmula
    assert filas[3] == ["", "-3.25", "", "2026-01-31", "", ""]
    assert stats.rows == 3


def test_csv_con_otro_separador_y_en_trozos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export, "CSV_CHUNK_BYTES", 50)
    trozos = list(iter_csv(COLUMNS, _batches(30, 7), delimiter=";", bom=False))

    assert len(trozos) > 3
    texto = b"".join(trozos).decode()
    filas = list(csv.reader(io.StringIO(texto), delimiter=";"))
    assert len(filas) == 31
    assert filas[0][0] == "Provincia"


def test_json_lista_de_objetos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export, "CSV_CHUNK_BYTES", 100)
    stats = ExportStats()
    datos = json.loads(b"".join(iter_json(COLUMNS, _batches(), stats=stats)))

    assert datos[0] == {
        "provincia": "Valencia",
        "importe": "1234.50",
        "cuota": 0.125,
        "fecha": "2026-12-01",
        "alta": "2026-12-01T10:30:00+00:00",
        "activo": True,
    }
    assert datos[2]["provincia"] is None
    assert stats.rows == 3
    assert json.loads(b"".join(iter_json(COLUMNS, []))) == []


def test_excel_con_tipos_formatos_y_cabecera(tmp_path: Path) -> None:
    ruta = tmp_path / "datos.xlsx"
    stats = write_xlsx(COLUMNS, _batches(), str(ruta))

    assert (stats.rows, stats.truncated) == (3, False)
    hoja = openpyxl.load_workbook(ruta).active
    assert hoja is not None
    assert [c.value for c in hoja[1]] == [
        "Provincia",
        "Importe",
        "cuota",
        "fecha",
        "alta",
        "activo",
    ]
    assert hoja.freeze_panes == "A2"
    fila = hoja[2]
    assert fila[0].value == "Valencia"
    assert fila[1].value == 1234.5
    assert fila[1].number_format == "#,##0.00 [$€-es-ES]"
    assert fila[2].number_format == "0.0%"
    assert fila[3].value == dt.datetime(2026, 12, 1)
    assert fila[3].number_format == "dd/mm/yyyy"
    assert fila[4].value == dt.datetime(2026, 12, 1, 10, 30)
    assert fila[5].value is True
    assert hoja["A3"].value == "=SUMA(A1)"
    assert hoja["A3"].data_type == "s"  # texto, no fórmula
    assert hoja["B3"].value is None


def test_excel_corta_en_el_maximo_de_filas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export, "EXCEL_MAX_ROWS", 4)
    stats = write_xlsx(COLUMNS, _batches(10, 3), str(tmp_path / "corto.xlsx"))

    assert (stats.rows, stats.truncated) == (4, True)
    assert openpyxl.load_workbook(tmp_path / "corto.xlsx").active.max_row == 5


@pytest.mark.parametrize(
    ("fmt", "tipo", "esperado"),
    [
        ("number", ColumnType.NUMBER, "#,##0.##"),
        ("number:0", ColumnType.NUMBER, "#,##0"),
        ("number:2", ColumnType.DECIMAL, "#,##0.00"),
        ("percent", ColumnType.NUMBER, "0%"),
        ("currency:USD", ColumnType.NUMBER, "[$$-en-US]#,##0.00"),
        ("currency:GBP", ColumnType.NUMBER, '#,##0.00 "GBP"'),
        ("text", ColumnType.INTEGER, "@"),
        ("time", ColumnType.DATETIME, "hh:mm:ss"),
        (None, ColumnType.DATETIME, "dd/mm/yyyy hh:mm:ss"),
        (None, ColumnType.INTEGER, None),
    ],
)
def test_formatos_de_excel(fmt: str | None, tipo: ColumnType, esperado: str | None) -> None:
    assert excel_format(ExportColumn("c", tipo, format=fmt)) == esperado


def test_tipos_de_contenido() -> None:
    assert ExportFormat.CSV.media_type.startswith("text/csv")
    assert ExportFormat.XLSX.media_type.endswith("spreadsheetml.sheet")
