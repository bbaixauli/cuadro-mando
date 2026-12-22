import datetime as dt
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Boolean, Column, MetaData, Table
from sqlalchemy.dialects import oracle, postgresql
from sqlalchemy.dialects.oracle.base import OracleDialect
from sqlalchemy.schema import CreateTable

from cuadro_mando.db.types import PortableJSON, UTCDateTime


def _ddl(dialect: object) -> str:
    table = Table(
        "t",
        MetaData(),
        Column("j", PortableJSON()),
        Column("d", UTCDateTime()),
        Column("b", Boolean()),
    )
    return str(CreateTable(table).compile(dialect=dialect))  # type: ignore[arg-type]


def _oracle_19c() -> OracleDialect:
    d = oracle.dialect()  # type: ignore[no-untyped-call]
    d.server_version_info = (19, 0)
    d.supports_native_boolean = False
    return d


def test_ddl_postgresql() -> None:
    ddl = _ddl(postgresql.dialect())  # type: ignore[no-untyped-call]

    assert "j JSONB" in ddl
    assert "d TIMESTAMP WITH TIME ZONE" in ddl
    assert "b BOOLEAN" in ddl


def test_ddl_oracle_19c() -> None:
    ddl = _ddl(_oracle_19c())

    assert "j CLOB" in ddl
    assert "d TIMESTAMP," in ddl
    assert "b SMALLINT" in ddl


def test_utcdatetime_rechaza_fechas_sin_zona() -> None:
    with pytest.raises(ValueError, match="zona horaria"):
        UTCDateTime().process_bind_param(
            dt.datetime(2026, 1, 1),  # noqa: DTZ001
            postgresql.dialect(),  # type: ignore[no-untyped-call]
        )


def test_utcdatetime_convierte_a_utc_y_quita_zona_en_oracle() -> None:
    madrid = dt.datetime(2026, 7, 1, 12, 0, tzinfo=ZoneInfo("Europe/Madrid"))

    stored = UTCDateTime().process_bind_param(madrid, _oracle_19c())

    assert stored == dt.datetime(2026, 7, 1, 10, 0)  # noqa: DTZ001


def test_utcdatetime_resultado_sin_zona_se_interpreta_como_utc() -> None:
    naive = dt.datetime(2026, 1, 1, 8)  # noqa: DTZ001
    result = UTCDateTime().process_result_value(naive, _oracle_19c())

    assert result == dt.datetime(2026, 1, 1, 8, tzinfo=dt.UTC)


def test_portablejson_serializa_en_oracle_y_no_en_postgresql() -> None:
    value = {"nombre": "Año", "n": [1, 2]}

    pg = postgresql.dialect()  # type: ignore[no-untyped-call]
    assert PortableJSON().process_bind_param(value, pg) is value
    stored = PortableJSON().process_bind_param(value, _oracle_19c())
    assert stored == '{"nombre":"Año","n":[1,2]}'
    assert PortableJSON().process_result_value(stored, _oracle_19c()) == value
