"""Ida y vuelta de los tipos portables contra el motor real."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Engine,
    Identity,
    MetaData,
    String,
    Table,
    Text,
    insert,
    inspect,
    select,
)

from cuadro_mando.db.naming import NAMING_CONVENTION
from cuadro_mando.db.types import PortableJSON, UTCDateTime

metadata = MetaData(naming_convention=NAMING_CONVENTION)
tipos = Table(
    "test_tipos",
    metadata,
    Column("id", BigInteger, Identity(), primary_key=True),
    Column("datos", PortableJSON()),
    Column("momento", UTCDateTime()),
    Column("activo", Boolean()),
    Column("texto", Text()),
    Column("nombre", String(100)),
)


@pytest.fixture(scope="module")
def tabla(engine: Engine) -> Iterator[Table]:
    metadata.drop_all(engine)
    metadata.create_all(engine)
    yield tipos
    metadata.drop_all(engine)


def _roundtrip(engine: Engine, **values: Any) -> Any:
    with engine.begin() as conn:
        new_id = conn.execute(insert(tipos).values(**values).returning(tipos.c.id)).scalar_one()
        return conn.execute(select(tipos).where(tipos.c.id == new_id)).one()


def test_json(engine: Engine, tabla: Table) -> None:
    datos = {"título": "Año 2026 - ñ", "lista": [1, 2.5, None, True], "anidado": {"a": {"b": []}}}

    assert _roundtrip(engine, datos=datos).datos == datos


def test_fecha_utc(engine: Engine, tabla: Table) -> None:
    madrid = dt.datetime(2026, 7, 1, 12, 30, 15, 123456, tzinfo=ZoneInfo("Europe/Madrid"))

    momento = _roundtrip(engine, momento=madrid).momento

    assert momento == madrid
    assert momento.tzinfo == dt.UTC


def test_booleano(engine: Engine, tabla: Table) -> None:
    assert _roundtrip(engine, activo=True).activo is True
    assert _roundtrip(engine, activo=False).activo is False


def test_texto_largo_y_unicode(engine: Engine, tabla: Table) -> None:
    texto = "áéíóú ñ € 漢字 " * 10_000

    assert _roundtrip(engine, texto=texto, nombre="Ñandú").texto == texto


def test_cadena_vacia_en_oracle_es_null(engine: Engine, tabla: Table) -> None:
    """Documenta la diferencia: no usar ``''`` con significado distinto de NULL."""
    nombre = _roundtrip(engine, nombre="").nombre

    assert nombre == ("" if engine.dialect.name == "postgresql" else None)


def test_oracle_en_modo_compatible_19c(engine: Engine, tabla: Table) -> None:
    if engine.dialect.name != "oracle":
        pytest.skip("solo Oracle")
    with engine.connect():
        pass
    dialect: Any = engine.dialect

    assert dialect.server_version_info[0] == 19
    assert dialect.supports_native_boolean is False
    tipos_columnas = {c["name"]: str(c["type"]) for c in inspect(engine).get_columns("test_tipos")}
    assert "BOOLEAN" not in tipos_columnas["activo"].upper()
    assert tipos_columnas["datos"].upper() == "CLOB"
