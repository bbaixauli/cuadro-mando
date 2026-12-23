"""Exportación de datasets a CSV, JSON y Excel, lote a lote.

- CSV y JSON se generan como iteradores de bytes: la API los envía en *streaming* sin tener el
  resultado entero en memoria.
- Excel se escribe con xlsxwriter en modo ``constant_memory`` (cada fila se vuelca a disco al
  pasar a la siguiente) con tipos reales (números, fechas, booleanos) y los formatos de columna de
  la consulta (``number:2``, ``percent:1``, ``currency:EUR``, ``date``…).
- En CSV, los textos que empiezan por ``=``, ``+``, ``-``, ``@``, tabulador o retorno de carro se
  escriben precedidos de ``'`` para que una hoja de cálculo no los ejecute como fórmulas
  (*CSV injection*). En Excel no hace falta: los textos se escriben siempre como texto.
"""

from __future__ import annotations

import csv
import datetime as dt
import decimal
import io
import json
import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import IO, Any

import pyarrow as pa
import xlsxwriter

from cuadro_mando.queries.params import ColumnType
from cuadro_mando.queries.service import json_value

EXCEL_MAX_ROWS = 1_048_575
"""Filas de datos que caben en una hoja (más la cabecera)."""
EXCEL_MAX_STRING = 32_767
CSV_CHUNK_BYTES = 64 * 1024
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class ExportFormat(StrEnum):
    CSV = "csv"
    JSON = "json"
    XLSX = "xlsx"

    @property
    def media_type(self) -> str:
        return {
            ExportFormat.CSV: "text/csv; charset=utf-8",
            ExportFormat.JSON: "application/json",
            ExportFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }[self]


@dataclass(frozen=True, slots=True)
class ExportColumn:
    name: str
    type: ColumnType
    label: str | None = None
    format: str | None = None

    @property
    def title(self) -> str:
        return self.label or self.name


@dataclass
class ExportStats:
    rows: int = 0
    truncated: bool = False


# --- CSV ------------------------------------------------------------------------------------------


def _csv_value(value: Any) -> Any:  # noqa: PLR0911 (un caso por tipo)
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return "'" + value if value.startswith(_FORMULA_PREFIXES) else value
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, (dt.date, dt.time, dt.datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return json_value(value)
    return value


def iter_csv(
    columns: list[ExportColumn],
    batches: Iterable[pa.RecordBatch],
    *,
    delimiter: str = ",",
    bom: bool = True,
    stats: ExportStats | None = None,
) -> Iterator[bytes]:
    """CSV (RFC 4180) con cabecera de etiquetas. Con ``bom``, Excel detecta que es UTF-8."""
    stats = stats if stats is not None else ExportStats()
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\r\n")
    writer.writerow([_csv_value(c.title) for c in columns])
    prefix = "\ufeff" if bom else ""
    for batch in batches:
        for row in zip(*(col.to_pylist() for col in batch.columns), strict=True):
            writer.writerow([_csv_value(v) for v in row])
            stats.rows += 1
            if buffer.tell() >= CSV_CHUNK_BYTES:
                yield (prefix + buffer.getvalue()).encode()
                prefix = ""
                buffer.seek(0)
                buffer.truncate()
    yield (prefix + buffer.getvalue()).encode()


# --- JSON -----------------------------------------------------------------------------------------


def iter_json(
    columns: list[ExportColumn],
    batches: Iterable[pa.RecordBatch],
    *,
    stats: ExportStats | None = None,
) -> Iterator[bytes]:
    """Lista de objetos ``{columna: valor}``. Decimales como texto (sin perder precisión)."""
    stats = stats if stats is not None else ExportStats()
    names = [c.name for c in columns]
    parts: list[str] = ["["]
    size = 1
    for batch in batches:
        for row in zip(*(col.to_pylist() for col in batch.columns), strict=True):
            item = json.dumps(
                {n: json_value(v) for n, v in zip(names, row, strict=True)}, ensure_ascii=False
            )
            parts.append(("\n" if stats.rows == 0 else ",\n") + item)
            size += len(item) + 2
            stats.rows += 1
            if size >= CSV_CHUNK_BYTES:
                yield "".join(parts).encode()
                parts, size = [], 0
    parts.append("\n]\n")
    yield "".join(parts).encode()


# --- Excel ----------------------------------------------------------------------------------------

_DEFAULT_FORMATS = {
    ColumnType.DATE: "dd/mm/yyyy",
    ColumnType.DATETIME: "dd/mm/yyyy hh:mm:ss",
    ColumnType.TIME: "hh:mm:ss",
}
_CURRENCIES = {"EUR": "#,##0.00 [$€-es-ES]", "USD": "[$$-en-US]#,##0.00"}


def excel_format(column: ExportColumn) -> str | None:  # noqa: PLR0911 (un caso por formato)
    """Formato de número de Excel para el formato de columna de la consulta."""
    kind, _, arg = (column.format or "").partition(":")
    if kind == "text":
        return "@"
    if kind == "number":
        return "#,##0" + ("." + "0" * int(arg) if arg and int(arg) else "") if arg else "#,##0.##"
    if kind == "percent":
        return "0" + ("." + "0" * int(arg) if arg and int(arg) else "") + "%"
    if kind == "currency":
        return _CURRENCIES.get(arg, f'#,##0.00 "{arg}"')
    if kind == "date":
        return "dd/mm/yyyy"
    if kind == "datetime":
        return "dd/mm/yyyy hh:mm:ss"
    if kind == "time":
        return "hh:mm:ss"
    return _DEFAULT_FORMATS.get(column.type)


def _naive(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=None) if value.tzinfo else value


def write_xlsx(
    columns: list[ExportColumn],
    batches: Iterable[pa.RecordBatch],
    target: str | IO[bytes],
    *,
    sheet_name: str = "Datos",
    stats: ExportStats | None = None,
) -> ExportStats:
    """Escribe el libro en ``target`` (ruta o fichero binario). Corta en el máximo de Excel."""
    stats = stats if stats is not None else ExportStats()
    book = xlsxwriter.Workbook(
        target,
        {"constant_memory": True, "strings_to_numbers": False, "strings_to_formulas": False},
    )
    try:
        sheet = book.add_worksheet(sheet_name[:31])
        header = book.add_format({"bold": True, "bg_color": "#E9ECEF", "bottom": 1})
        formats = []
        for i, column in enumerate(columns):
            number_format = excel_format(column)
            formats.append(
                book.add_format({"num_format": number_format}) if number_format else None
            )
            sheet.set_column(i, i, min(max(len(column.title) + 2, 10), 60))
        for i, column in enumerate(columns):
            sheet.write_string(0, i, column.title, header)
        sheet.freeze_panes(1, 0)
        row = 0
        for batch in batches:
            for values in zip(*(col.to_pylist() for col in batch.columns), strict=True):
                if row >= EXCEL_MAX_ROWS:
                    stats.truncated = True
                    break
                row += 1
                for i, value in enumerate(values):
                    _write_cell(sheet, row, i, value, formats[i])
            if stats.truncated:
                break
        stats.rows = row
        if columns:
            sheet.autofilter(0, 0, max(row, 1), len(columns) - 1)
    finally:
        book.close()
    return stats


def _write_cell(sheet: Any, row: int, col: int, value: Any, fmt: Any) -> None:
    if value is None:
        return
    if isinstance(value, bool):
        sheet.write_boolean(row, col, value, fmt)
        return
    if isinstance(value, (int, float, decimal.Decimal)):
        number = float(value)
        if math.isfinite(number):
            sheet.write_number(row, col, number, fmt)
        else:
            sheet.write_string(row, col, str(value), fmt)
        return
    if isinstance(value, dt.datetime):
        sheet.write_datetime(row, col, _naive(value), fmt)
        return
    if isinstance(value, (dt.date, dt.time)):
        sheet.write_datetime(row, col, value, fmt)
        return
    if isinstance(value, dt.timedelta):
        sheet.write_number(row, col, value.total_seconds(), fmt)
        return
    text = value if isinstance(value, str) else str(json_value(value))
    sheet.write_string(row, col, text[:EXCEL_MAX_STRING], fmt)
