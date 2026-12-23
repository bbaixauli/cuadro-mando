"""Parámetros de consulta con la lista de valores permitidos sacada de una tabla interna."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.auth.authz import object_permissions
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Principal
from cuadro_mando.db.models import InternalTable, InternalTableRow
from cuadro_mando.queries.params import (
    MAX_CHOICES,
    Choice,
    ParameterDef,
    ParameterValueError,
    normalize_value,
)


def load_parameters(
    db: Session, raw: Iterable[Mapping[str, Any] | ParameterDef]
) -> list[ParameterDef]:
    """Definiciones de parámetros con ``choices`` rellenado desde su tabla (``choices_from``).

    Si la tabla ya no existe, la lista queda vacía (ningún valor es válido).
    """
    result = []
    for item in raw:
        param = item if isinstance(item, ParameterDef) else ParameterDef.model_validate(item)
        if param.choices_from is not None:
            param = param.model_copy(update={"choices": table_choices(db, param)})
        result.append(param)
    return result


def table_choices(db: Session, param: ParameterDef) -> list[Choice]:
    source = param.choices_from
    if source is None:
        return []
    choices: list[Choice] = []
    seen: set[Any] = set()
    for data in db.scalars(
        select(InternalTableRow.data)
        .where(InternalTableRow.table_id == source.table_id)
        .order_by(InternalTableRow.id)
    ):
        raw = data.get(source.value_column)
        if raw is None:
            continue
        try:
            value = normalize_value(param.type, raw)
        except ParameterValueError:
            continue
        key = repr(value)
        if key in seen:
            continue
        seen.add(key)
        label = data.get(source.label_column) if source.label_column else None
        choices.append(Choice(value=value, label=str(label)[:200] if label is not None else None))
        if len(choices) >= MAX_CHOICES:
            break
    return choices


def check_sources(
    db: Session, principal: Principal, parameters: Iterable[ParameterDef]
) -> str | None:
    """Mensaje de error si algún ``choices_from`` apunta a una tabla que no existe (o que el
    usuario no puede ver: sus valores los vería cualquiera con acceso a la consulta) o a una
    columna que no tiene."""
    for param in parameters:
        source = param.choices_from
        if source is None:
            continue
        table = db.get(InternalTable, source.table_id)
        if table is None or ObjectPermission.VIEW not in object_permissions(
            db, principal, ObjectType.TABLE, table.id
        ):
            return f"Parámetro {param.name}: la tabla interna {source.table_id} no existe"
        names = {c["name"] for c in table.columns}
        for column in (source.value_column, source.label_column):
            if column is not None and column not in names:
                return f"Parámetro {param.name}: la tabla {table.name} no tiene la columna {column}"
    return None
