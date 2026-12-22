"""Tipos de columna portables entre PostgreSQL y Oracle ≥ 19c."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from sqlalchemy import DateTime, Dialect, Text
from sqlalchemy.dialects import oracle, postgresql
from sqlalchemy.types import TypeDecorator, TypeEngine


class PortableJSON(TypeDecorator[Any]):
    """JSON: ``JSONB`` en PostgreSQL y ``CLOB`` con JSON serializado en Oracle.

    Oracle 19c no tiene tipo JSON nativo. No se debe consultar dentro del JSON en SQL (no es
    portable): se usa para datos que la aplicación lee completos (configuración, especificaciones…).
    Las mutaciones in situ no se detectan: reasigna el valor o usa ``MutableDict``.
    """

    impl = Text
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(postgresql.JSONB())
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        if value is None or dialect.name == "postgresql":
            return value
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    def process_result_value(self, value: Any, dialect: Dialect) -> Any:
        if value is None or dialect.name == "postgresql":
            return value
        return json.loads(value)


class UTCDateTime(TypeDecorator[dt.datetime]):
    """Fecha y hora siempre en UTC y con zona horaria en Python.

    - PostgreSQL: ``TIMESTAMP WITH TIME ZONE``.
    - Oracle: ``TIMESTAMP`` con el valor en UTC. Se evita ``TIMESTAMP WITH TIME ZONE`` porque el
      driver enlaza ``datetime`` sin zona y Oracle lo interpretaría con la zona de la sesión.

    Rechaza ``datetime`` sin zona horaria para evitar ambigüedades.
    """

    impl = DateTime
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "oracle":
            return dialect.type_descriptor(oracle.TIMESTAMP(timezone=False))
        return dialect.type_descriptor(DateTime(timezone=True))

    def process_bind_param(self, value: dt.datetime | None, dialect: Dialect) -> dt.datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("UTCDateTime requiere un datetime con zona horaria")
        value = value.astimezone(dt.UTC)
        return value.replace(tzinfo=None) if dialect.name == "oracle" else value

    def process_result_value(self, value: Any, dialect: Dialect) -> dt.datetime | None:  # noqa: ARG002
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=dt.UTC)  # type: ignore[no-any-return]
        return value.astimezone(dt.UTC)  # type: ignore[no-any-return]


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)
