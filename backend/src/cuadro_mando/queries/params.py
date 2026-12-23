"""Parámetros de las consultas (``:nombre``) y metadatos de las columnas del resultado.

Un parámetro tiene tipo, si es obligatorio, valor por defecto y, opcionalmente, una lista fija de
valores permitidos. Los valores llegan como JSON (texto ISO para fechas) y se convierten al tipo de
Python que enlaza el driver; nunca se concatenan en el SQL.
"""

from __future__ import annotations

import datetime as dt
import decimal
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from cuadro_mando.db.models import ServerEngine

MAX_PARAMETERS = 50
MAX_CHOICES = 500
PARAM_NAME = r"^[A-Za-z_][A-Za-z0-9_]*$"


class ParamType(StrEnum):
    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    DATE = "date"
    DATETIME = "datetime"
    BOOLEAN = "boolean"


class ParameterValueError(ValueError):
    """Valor que no corresponde al tipo del parámetro."""


def _coerce(param_type: ParamType, value: Any) -> Any:  # noqa: PLR0911, PLR0912 (un caso por tipo)
    if value is None:
        return None
    match param_type:
        case ParamType.STRING:
            if isinstance(value, (dict, list)):
                raise ParameterValueError("se esperaba un texto")
            return str(value)
        case ParamType.INTEGER:
            if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
                raise ParameterValueError("se esperaba un número entero")
            try:
                return int(value)
            except (TypeError, ValueError) as exc:
                raise ParameterValueError("se esperaba un número entero") from exc
        case ParamType.NUMBER:
            if isinstance(value, bool):
                raise ParameterValueError("se esperaba un número")
            try:
                number = decimal.Decimal(str(value))
            except decimal.InvalidOperation as exc:
                raise ParameterValueError("se esperaba un número") from exc
            if not number.is_finite():
                raise ParameterValueError("se esperaba un número")
            return number
        case ParamType.DATE:
            if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
                return value
            try:
                return dt.date.fromisoformat(str(value))
            except ValueError as exc:
                raise ParameterValueError("se esperaba una fecha AAAA-MM-DD") from exc
        case ParamType.DATETIME:
            if isinstance(value, dt.datetime):
                return value
            try:
                return dt.datetime.fromisoformat(str(value))
            except ValueError as exc:
                raise ParameterValueError("se esperaba una fecha y hora ISO 8601") from exc
        case ParamType.BOOLEAN:
            if isinstance(value, bool):
                return value
            if value in {"true", "false"}:
                return value == "true"
            raise ParameterValueError("se esperaba verdadero o falso")


def _to_json(value: Any) -> Any:
    """Valor convertido de vuelta a JSON (para guardar valores por defecto y opciones)."""
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def normalize_value(param_type: ParamType, value: Any) -> Any:
    """Valor convertido al tipo del parámetro y de vuelta a JSON (o ``ParameterValueError``)."""
    return _to_json(_coerce(param_type, value))


class Choice(BaseModel):
    value: Any
    label: Annotated[str, Field(max_length=200)] | None = None


class ChoicesFrom(BaseModel):
    """Valores permitidos sacados de una tabla interna."""

    table_id: int
    value_column: Annotated[str, Field(min_length=1, max_length=64)]
    label_column: Annotated[str, Field(min_length=1, max_length=64)] | None = None


class ParameterDef(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=30, pattern=PARAM_NAME)]
    label: Annotated[str, Field(max_length=200)] | None = None
    type: ParamType = ParamType.STRING
    required: bool = True
    default: Any = None
    choices: Annotated[list[Choice], Field(max_length=MAX_CHOICES)] | None = Field(
        default=None, description="Lista fija de valores permitidos."
    )
    choices_from: ChoicesFrom | None = Field(
        default=None,
        description="Valores permitidos desde una tabla interna (al leer la consulta, `choices` "
        "trae los valores actuales de la tabla).",
    )

    def stored(self) -> dict[str, Any]:
        """Definición para guardar: con ``choices_from``, las opciones no se guardan (se leen de
        la tabla cada vez)."""
        return self.model_dump(
            mode="json", exclude={"choices"} if self.choices_from is not None else None
        )

    @field_validator("name")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.lower()

    @model_validator(mode="after")
    def _check_values(self) -> Self:
        try:
            if self.choices is not None:
                for choice in self.choices:
                    choice.value = _to_json(_coerce(self.type, choice.value))
            if self.default is not None:
                self.default = _to_json(_coerce(self.type, self.default))
        except ParameterValueError as exc:
            raise ValueError(f"Parámetro {self.name}: {exc}") from exc
        if (
            self.default is not None
            and self.choices is not None
            and self.choices_from is None
            and self.default not in [c.value for c in self.choices]
        ):
            raise ValueError(f"Parámetro {self.name}: el valor por defecto no está en la lista")
        return self


Parameters = Annotated[list[ParameterDef], Field(max_length=MAX_PARAMETERS)]


def check_unique(parameters: Sequence[ParameterDef]) -> list[ParameterDef]:
    names = [p.name for p in parameters]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        raise ValueError(f"Parámetros repetidos: {', '.join(repeated)}")
    return list(parameters)


class ParameterBindingError(ValueError):
    def __init__(self, name: str, message: str) -> None:
        self.name = name
        super().__init__(f"Parámetro {name}: {message}")


def resolve_values(
    parameters: Sequence[ParameterDef],
    values: Mapping[str, Any],
    engine: ServerEngine,
) -> dict[str, Any]:
    """Valores para enlazar: los dados, o el valor por defecto; convertidos y comprobados."""
    resolved: dict[str, Any] = {}
    for param in parameters:
        raw = values.get(param.name)
        if raw is None or raw == "":
            raw = param.default
        if raw is None:
            if param.required:
                raise ParameterBindingError(param.name, "es obligatorio")
            resolved[param.name] = None
            continue
        try:
            value = _coerce(param.type, raw)
        except ParameterValueError as exc:
            raise ParameterBindingError(param.name, str(exc)) from exc
        if param.choices is not None and _to_json(value) not in [c.value for c in param.choices]:
            raise ParameterBindingError(param.name, "el valor no está en la lista permitida")
        if engine == ServerEngine.ORACLE and isinstance(value, bool):
            value = int(value)  # Oracle < 23 no tiene booleanos en SQL
        resolved[param.name] = value
    return resolved


# --- Columnas del resultado --------------------------------------------------------------------


class ColumnType(StrEnum):
    """Tipo lógico de una columna, derivado de su tipo Arrow."""

    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    DECIMAL = "decimal"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"
    TIME = "time"
    DURATION = "duration"
    BINARY = "binary"


COLUMN_FORMAT = r"^(text|number(:[0-6])?|percent(:[0-6])?|currency:[A-Z]{3}|date|datetime|time)$"


class ColumnMeta(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=128)]
    type: ColumnType | None = None
    source_type: Annotated[str, Field(max_length=128)] | None = None
    label: Annotated[str, Field(max_length=200)] | None = None
    format: Annotated[str, Field(pattern=COLUMN_FORMAT)] | None = Field(
        default=None,
        description=(
            "Formato de presentación: text, number[:decimales], percent[:decimales], "
            "currency:EUR, date, datetime o time."
        ),
    )
    description: Annotated[str, Field(max_length=500)] | None = None


Columns = Annotated[list[ColumnMeta], Field(max_length=1000)]
