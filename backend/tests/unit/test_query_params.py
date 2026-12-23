"""Definición de parámetros, conversión de valores y metadatos de columnas."""

from __future__ import annotations

import datetime as dt
import decimal

import pyarrow as pa
import pytest
from pydantic import ValidationError

from cuadro_mando.db.models import ServerEngine
from cuadro_mando.queries.params import (
    ColumnMeta,
    ColumnType,
    ParameterBindingError,
    ParameterDef,
    ParamType,
    check_unique,
    resolve_values,
)
from cuadro_mando.queries.service import column_type, json_value

PG = ServerEngine.POSTGRESQL


def _p(**kwargs: object) -> ParameterDef:
    return ParameterDef.model_validate(kwargs)


def test_normaliza_nombres_y_valida_defectos_y_opciones() -> None:
    p = _p(name="Desde", type="date", default="2026-01-31")
    assert p.name == "desde"
    assert p.default == "2026-01-31"
    n = _p(name="n", type="number", choices=[{"value": "1.5"}, {"value": 2}], default=2)
    assert [c.value for c in n.choices or []] == [1.5, 2]


@pytest.mark.parametrize(
    "datos",
    [
        {"name": "1x"},
        {"name": "con espacio"},
        {"name": "a", "type": "integer", "default": "abc"},
        {"name": "a", "type": "date", "default": "31/01/2026"},
        {"name": "a", "type": "integer", "default": 1.5},
        {"name": "a", "choices": [{"value": "x"}], "default": "y"},
        {"name": "a", "type": "boolean", "default": "quizá"},
    ],
)
def test_rechaza_definiciones_invalidas(datos: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ParameterDef.model_validate(datos)


def test_nombres_repetidos() -> None:
    with pytest.raises(ValueError, match="repetidos: a"):
        check_unique([_p(name="a"), _p(name="A"), _p(name="b")])


def test_resuelve_valores_con_tipos_y_defectos() -> None:
    params = [
        _p(name="texto"),
        _p(name="entero", type="integer"),
        _p(name="numero", type="number"),
        _p(name="fecha", type="date", default="2026-02-01"),
        _p(name="momento", type="datetime"),
        _p(name="si", type="boolean"),
        _p(name="opcional", required=False),
    ]
    valores = resolve_values(
        params,
        {
            "texto": 12,
            "entero": "7",
            "numero": "1.25",
            "momento": "2026-02-01T10:30:00",
            "si": "true",
            "opcional": "",
        },
        PG,
    )
    assert valores == {
        "texto": "12",
        "entero": 7,
        "numero": decimal.Decimal("1.25"),
        "fecha": dt.date(2026, 2, 1),
        "momento": dt.datetime(2026, 2, 1, 10, 30),
        "si": True,
        "opcional": None,
    }


def test_booleanos_en_oracle_como_enteros() -> None:
    assert resolve_values([_p(name="b", type="boolean")], {"b": False}, ServerEngine.ORACLE) == {
        "b": 0
    }


@pytest.mark.parametrize(
    ("param", "valores", "mensaje"),
    [
        (_p(name="a"), {}, "obligatorio"),
        (_p(name="a", type="integer"), {"a": "x"}, "entero"),
        (_p(name="a", type="number"), {"a": "NaN"}, "número"),
        (_p(name="a", choices=[{"value": "x"}]), {"a": "y"}, "lista"),
        (_p(name="a", type="string"), {"a": ["x"]}, "texto"),
    ],
)
def test_errores_de_valores(param: ParameterDef, valores: dict[str, object], mensaje: str) -> None:
    with pytest.raises(ParameterBindingError, match=mensaje) as exc:
        resolve_values([param], valores, PG)
    assert exc.value.name == "a"


def test_formato_de_columnas() -> None:
    assert ColumnMeta(name="a", format="number:2").format == "number:2"
    assert ColumnMeta(name="a", format="currency:EUR").format == "currency:EUR"
    with pytest.raises(ValidationError):
        ColumnMeta(name="a", format="<script>")


@pytest.mark.parametrize(
    ("tipo", "esperado"),
    [
        (pa.int64(), ColumnType.INTEGER),
        (pa.float64(), ColumnType.NUMBER),
        (pa.decimal128(10, 2), ColumnType.DECIMAL),
        (pa.string(), ColumnType.STRING),
        (pa.bool_(), ColumnType.BOOLEAN),
        (pa.date32(), ColumnType.DATE),
        (pa.timestamp("us", tz="UTC"), ColumnType.DATETIME),
        (pa.time64("us"), ColumnType.TIME),
        (pa.duration("us"), ColumnType.DURATION),
        (pa.binary(), ColumnType.BINARY),
    ],
)
def test_tipo_logico_de_columna(tipo: pa.DataType, esperado: ColumnType) -> None:
    assert column_type(tipo) == esperado


def test_valores_json() -> None:
    assert json_value(decimal.Decimal("12345678901234567890.12")) == "12345678901234567890.12"
    assert json_value(dt.date(2026, 1, 2)) == "2026-01-02"
    assert json_value(dt.timedelta(minutes=1)) == 60.0
    assert json_value(float("inf")) == "inf"
    assert json_value(b"\x00\x01") == "AAE="
    assert json_value(b"x" * 100).endswith("…")
    assert ParamType("date") is ParamType.DATE
