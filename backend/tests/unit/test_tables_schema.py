"""Tablas internas: definición, conversión de valores y lectura de ficheros a importar."""

from __future__ import annotations

import datetime as dt
import io
from typing import Any

import pytest
from openpyxl import Workbook
from pydantic import ValidationError

from cuadro_mando.tables.schema import (
    CellError,
    RowError,
    TableColumnType,
    TableDefinition,
    coerce,
    row_key,
    validate_row,
)
from cuadro_mando.tables.service import FileFormatError, read_file

T = TableColumnType


def _definicion() -> TableDefinition:
    return TableDefinition.model_validate(
        {
            "columns": [
                {"name": "codigo", "type": "string", "label": "Código"},
                {"name": "nombre", "type": "string", "required": True},
                {"name": "plazas", "type": "integer"},
                {"name": "activo", "type": "boolean"},
                {"name": "alta", "type": "date"},
            ],
            "key_columns": ["CODIGO"],
        }
    )


def test_definicion_normaliza_la_clave_y_la_hace_obligatoria() -> None:
    d = _definicion()
    assert d.key_columns == ["codigo"]
    assert d.column("codigo") is not None
    assert d.column("CODIGO").required  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("datos", "mensaje"),
    [
        ({"columns": [{"name": "a"}, {"name": "A"}], "key_columns": ["a"]}, "repetidas"),
        ({"columns": [{"name": "a"}], "key_columns": ["b"]}, "no existe"),
        ({"columns": [{"name": "a"}], "key_columns": ["a", "a"]}, "repetidas"),
        ({"columns": [{"name": "1a"}], "key_columns": ["1a"]}, "pattern"),
        ({"columns": [], "key_columns": ["a"]}, "at least 1"),
    ],
)
def test_definiciones_no_validas(datos: dict[str, Any], mensaje: str) -> None:
    with pytest.raises(ValidationError, match=mensaje):
        TableDefinition.model_validate(datos)


@pytest.mark.parametrize(
    ("tipo", "entrada", "esperado"),
    [
        (T.STRING, "  hola ", "hola"),
        (T.STRING, 46001.0, "46001"),  # códigos numéricos de Excel
        (T.STRING, "", None),
        (T.INTEGER, "1.234", 1234),
        (T.INTEGER, "12", 12),
        (T.INTEGER, 7.0, 7),
        (T.NUMBER, "1,5", 1.5),
        (T.NUMBER, "1.234,56", 1234.56),
        (T.NUMBER, "1,234.56", 1234.56),
        (T.NUMBER, 3, 3),
        (T.BOOLEAN, "Sí", True),
        (T.BOOLEAN, "no", False),
        (T.BOOLEAN, "1", True),
        (T.BOOLEAN, False, False),
        (T.DATE, "2026-12-31", "2026-12-31"),
        (T.DATE, "31/12/2026", "2026-12-31"),
        (T.DATE, dt.datetime(2026, 1, 2, 10, 0), "2026-01-02"),
        (T.DATETIME, "31/12/2026 23:15", "2026-12-31T23:15:00"),
        (T.DATETIME, "2026-06-01T10:00:00+02:00", "2026-06-01T08:00:00"),
        (T.DATETIME, dt.date(2026, 3, 1), "2026-03-01T00:00:00"),
        (T.INTEGER, None, None),
    ],
)
def test_conversion(tipo: TableColumnType, entrada: object, esperado: object) -> None:
    assert coerce(tipo, entrada) == esperado


@pytest.mark.parametrize(
    ("tipo", "entrada"),
    [
        (T.INTEGER, "1,5"),
        (T.INTEGER, True),
        (T.NUMBER, "abc"),
        (T.NUMBER, "nan"),
        (T.BOOLEAN, "quizá"),
        (T.DATE, "31/02/2026"),
        (T.DATETIME, "mañana"),
        (T.STRING, "x" * 4001),
    ],
)
def test_conversion_no_valida(tipo: TableColumnType, entrada: object) -> None:
    with pytest.raises(CellError):
        coerce(tipo, entrada)


def test_validar_fila_reune_todos_los_problemas() -> None:
    d = _definicion()
    with pytest.raises(RowError) as exc:
        validate_row(d, {"plazas": "muchas", "otra": 1})
    mensajes = exc.value.messages
    assert any("desconocidas: otra" in m for m in mensajes)
    assert "codigo: es obligatoria" in mensajes
    assert "nombre: es obligatoria" in mensajes
    assert any(m.startswith("plazas:") for m in mensajes)


def test_validar_fila_y_clave() -> None:
    d = _definicion()
    fila = validate_row(d, {"CODIGO": "V1", "nombre": "Valencia", "activo": "sí"})
    assert fila == {
        "codigo": "V1",
        "nombre": "Valencia",
        "plazas": None,
        "activo": True,
        "alta": None,
    }
    assert row_key(d, fila) == '["V1"]'


def test_lee_csv_con_punto_y_coma_y_etiquetas() -> None:
    contenido = "Código;nombre;plazas\nV1;Valencia;10\n\n;;\nA2;Alicante;\n".encode()
    filas = read_file(contenido, "datos.csv", _definicion())
    assert filas == [
        (2, {"codigo": "V1", "nombre": "Valencia", "plazas": "10"}),
        (5, {"codigo": "A2", "nombre": "Alicante", "plazas": ""}),
    ]


def test_lee_csv_en_windows_1252() -> None:
    contenido = "codigo,nombre\nC1,Castellón\n".encode("cp1252")
    assert read_file(contenido, "x.csv", _definicion())[0][1]["nombre"] == "Castellón"


def test_lee_excel() -> None:
    libro = Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.append(["codigo", "nombre", "alta"])
    hoja.append([46001, "Valencia", dt.datetime(2026, 1, 15)])
    buffer = io.BytesIO()
    libro.save(buffer)
    filas = read_file(buffer.getvalue(), "datos.xlsx", _definicion())
    assert filas == [(2, {"codigo": 46001, "nombre": "Valencia", "alta": dt.datetime(2026, 1, 15)})]


@pytest.mark.parametrize(
    ("contenido", "nombre", "mensaje"),
    [
        (b"codigo,desconocida\n1,2\n", "x.csv", "desconocidas"),
        (b"codigo,codigo\n1,2\n", "x.csv", "repetida"),
        (b"", "x.csv", "vac"),
        (b"abc", "x.pdf", "Formato"),
        (b"no es excel", "x.xlsx", "Excel"),
    ],
)
def test_ficheros_no_validos(contenido: bytes, nombre: str, mensaje: str) -> None:
    with pytest.raises(FileFormatError, match=mensaje):
        read_file(contenido, nombre, _definicion())
