"""Configuración de la seguridad de datos de un dataset (permiso ``edit``): reglas de fila.

Ver ``cuadro_mando.datasets.security`` para cómo se aplican.
"""

from __future__ import annotations

from typing import Annotated, Any, Self

import structlog
from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import AppError, ErrorResponse
from cuadro_mando.api.v1.datasets import DatasetColumn, _columns, _current, _get
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.authz import accessible_object_ids, object_permissions
from cuadro_mando.auth.deps import CurrentPrincipal
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Principal
from cuadro_mando.config import LlmDataPolicy, Settings
from cuadro_mando.datasets.query import MAX_VALUES
from cuadro_mando.datasets.security import (
    BUILTIN_ATTRIBUTES,
    agg_rules,
    exempt_role_ids,
    rules,
)
from cuadro_mando.db.models import (
    Dataset,
    DatasetAggRule,
    DatasetRowRule,
    InternalTable,
    Role,
    RowRuleSource,
    User,
    dataset_row_exempt,
)

log = structlog.get_logger(__name__)
router = APIRouter(
    prefix="/datasets/{dataset_id}/security",
    tags=["seguridad de datos"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)

MAX_RULES = 100


class InvalidSecurityError(AppError):
    status_code = 422
    code = "invalid_security"


ColumnRef = Annotated[str, Field(min_length=1, max_length=200)]


class RowRuleIn(BaseModel):
    role_id: int | None = Field(default=None, description="Rol; `null`: todos los usuarios.")
    column: Annotated[str, Field(min_length=1, max_length=200)]
    source: RowRuleSource
    attribute: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    values: Annotated[list[Any], Field(max_length=MAX_VALUES)] | None = None
    table_id: int | None = Field(default=None, description="Tabla interna de mapeo.")
    table_match_column: ColumnRef | None = Field(
        default=None,
        description="Columna de la tabla que se compara con el atributo del usuario "
        "(`attribute`, `username` por defecto).",
    )
    table_value_column: ColumnRef | None = Field(
        default=None, description="Columna de la tabla con los valores permitidos."
    )

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.source == RowRuleSource.ATTRIBUTE and not self.attribute:
            raise ValueError("Una regla de atributo necesita «attribute»")
        if self.source == RowRuleSource.FIXED and not self.values:
            raise ValueError("Una regla de valores fijos necesita «values»")
        if self.source == RowRuleSource.TABLE and not (
            self.table_id and self.table_match_column and self.table_value_column
        ):
            raise ValueError(
                "Una regla de tabla necesita «table_id», «table_match_column» y "
                "«table_value_column»"
            )
        return self


class RowRuleOut(RowRuleIn):
    id: int


class AggRuleIn(BaseModel):
    role_id: int | None = Field(default=None, description="Rol; `null`: todos los usuarios.")
    group_by: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=200)]], Field(max_length=50)
    ] = Field(default=[], description="Columnas por las que se permite agrupar y filtrar.")
    min_group_size: Annotated[int, Field(ge=2, le=1_000_000)] | None = Field(
        default=None, description="Se omiten los grupos con menos filas."
    )


class AggRuleOut(AggRuleIn):
    id: int


class SecurityIn(BaseModel):
    row_security: bool
    exempt_role_ids: list[int] = []
    rules: Annotated[list[RowRuleIn], Field(max_length=MAX_RULES)] = []
    aggregation_rules: Annotated[list[AggRuleIn], Field(max_length=MAX_RULES)] = []


class LlmAccessIn(BaseModel):
    allowed: bool | None = Field(
        description=(
            "Permitir enviar al LLM agregados o una muestra acotada. Nulo: sin decidir, vale "
            "lo que diga la política de datos del LLM."
        )
    )
    masked_columns: Annotated[list[ColumnRef], Field(max_length=500)] = Field(
        default=[], description="Columnas cuyos valores nunca se envían."
    )


class LlmAccessOut(LlmAccessIn):
    effective: bool = Field(
        description="Si se envía de hecho (lo decidido o el valor por defecto)."
    )
    default: bool = Field(description="Valor que se aplica si no se decide.")
    policy: LlmDataPolicy


class SecurityOut(BaseModel):
    row_security: bool
    exempt_role_ids: list[int]
    rules: list[RowRuleOut]
    aggregation_rules: list[AggRuleOut]
    columns: list[DatasetColumn]
    """Columnas del último snapshot (las que pueden usar las reglas)."""
    attributes: list[str]
    """Atributos de usuario conocidos: los de serie, los LDAP configurados y los que ya tienen
    los usuarios."""
    tables: list[TableRef]
    llm: LlmAccessOut
    """Tablas internas que el usuario puede ver (para las reglas de tabla de mapeo)."""


class TableRef(BaseModel):
    id: int
    name: str
    columns: list[str]


def _tables(db: Session, principal: Principal) -> list[TableRef]:
    ids = accessible_object_ids(db, principal, ObjectType.TABLE, ObjectPermission.VIEW)
    stmt = select(InternalTable).order_by(InternalTable.name)
    if ids is not None:
        if not ids:
            return []
        stmt = stmt.where(InternalTable.id.in_(sorted(ids)))
    return [
        TableRef(id=t.id, name=t.name, columns=[c["name"] for c in t.columns])
        for t in db.scalars(stmt)
    ]


def _attributes(db: SessionDep, settings: SettingsDep) -> list[str]:
    seen: set[str] = set(settings.ldap.extra_attributes)
    for attributes in db.scalars(select(User.attributes).where(User.attributes.is_not(None))):
        seen.update((attributes or {}).keys())
    return [*BUILTIN_ATTRIBUTES, *sorted(seen - set(BUILTIN_ATTRIBUTES))]


def _out(
    db: SessionDep, settings: SettingsDep, principal: Principal, dataset_id: int
) -> SecurityOut:
    dataset = db.get_one(Dataset, dataset_id)
    return SecurityOut(
        row_security=dataset.row_security,
        exempt_role_ids=sorted(exempt_role_ids(db, dataset.id)),
        rules=[
            RowRuleOut(
                id=r.id,
                role_id=r.role_id,
                column=r.column_name,
                source=RowRuleSource(r.source),
                attribute=r.attribute,
                values=r.fixed_values,
                table_id=r.table_id,
                table_match_column=r.table_match_column,
                table_value_column=r.table_value_column,
            )
            for r in rules(db, dataset.id)
        ],
        aggregation_rules=[
            AggRuleOut(
                id=r.id, role_id=r.role_id, group_by=r.group_by, min_group_size=r.min_group_size
            )
            for r in agg_rules(db, dataset.id)
        ],
        columns=_columns(dataset, _current(db, dataset)),
        attributes=_attributes(db, settings),
        tables=_tables(db, principal),
        llm=_llm_access(settings, dataset),
    )


def _llm_access(settings: Settings, dataset: Dataset) -> LlmAccessOut:
    limits = settings.llm.limits()
    return LlmAccessOut(
        allowed=dataset.llm_allowed,
        masked_columns=dataset.llm_masked_columns or [],
        effective=dataset.llm_allowed_with(limits.datasets_allowed_by_default),
        default=limits.datasets_allowed_by_default,
        policy=limits.policy,
    )


def _check_tables(db: Session, principal: Principal, row_rules: list[RowRuleIn]) -> None:
    """Las tablas de mapeo existen, el usuario puede verlas y tienen las columnas indicadas."""
    for rule in row_rules:
        if rule.source != RowRuleSource.TABLE or rule.table_id is None:
            continue
        table = db.get(InternalTable, rule.table_id)
        if table is None or ObjectPermission.VIEW not in object_permissions(
            db, principal, ObjectType.TABLE, table.id
        ):
            raise InvalidSecurityError(f"La tabla interna {rule.table_id} no existe")
        names = {c["name"] for c in table.columns}
        for column in (rule.table_match_column, rule.table_value_column):
            if column not in names:
                raise InvalidSecurityError(f"La tabla {table.name} no tiene la columna {column}")


@router.get("", response_model=SecurityOut, summary="Seguridad de datos de un dataset")
def get_security(
    dataset_id: int, db: SessionDep, settings: SettingsDep, principal: CurrentPrincipal
) -> SecurityOut:
    _get(db, principal, dataset_id, ObjectPermission.EDIT)
    return _out(db, settings, principal, dataset_id)


@router.put(
    "",
    response_model=SecurityOut,
    summary="Configurar la seguridad de datos",
    description="Sustituye la configuración entera: activación, roles exentos y reglas.",
    responses={422: {"model": ErrorResponse}},
)
def put_security(  # noqa: PLR0917 (ruta, cuerpo y dependencias)
    dataset_id: int,
    body: SecurityIn,
    db: SessionDep,
    settings: SettingsDep,
    principal: CurrentPrincipal,
    audit: AuditDep,
) -> SecurityOut:
    dataset, _ = _get(db, principal, dataset_id, ObjectPermission.EDIT)
    role_ids = (
        {r.role_id for r in body.rules if r.role_id is not None}
        | {a.role_id for a in body.aggregation_rules if a.role_id is not None}
        | set(body.exempt_role_ids)
    )
    existing = set(db.scalars(select(Role.id).where(Role.id.in_(role_ids)))) if role_ids else set()
    if missing := role_ids - existing:
        raise InvalidSecurityError(f"Roles desconocidos: {sorted(missing)}")
    columns = {c.name for c in _columns(dataset, _current(db, dataset))}
    used = {r.column for r in body.rules} | {c for a in body.aggregation_rules for c in a.group_by}
    if columns and (unknown := used - columns):
        raise InvalidSecurityError(f"Columnas desconocidas: {', '.join(sorted(unknown))}")
    _check_tables(db, principal, body.rules)

    dataset.row_security = body.row_security
    db.execute(delete(DatasetRowRule).where(DatasetRowRule.dataset_id == dataset.id))
    db.execute(delete(dataset_row_exempt).where(dataset_row_exempt.c.dataset_id == dataset.id))
    db.execute(delete(DatasetAggRule).where(DatasetAggRule.dataset_id == dataset.id))
    for agg in body.aggregation_rules:
        db.add(
            DatasetAggRule(
                dataset_id=dataset.id,
                role_id=agg.role_id,
                group_by=list(dict.fromkeys(agg.group_by)),
                min_group_size=agg.min_group_size,
            )
        )
    for position, rule in enumerate(body.rules):
        db.add(
            DatasetRowRule(
                dataset_id=dataset.id,
                role_id=rule.role_id,
                column_name=rule.column,
                source=rule.source.value,
                attribute=rule.attribute
                if rule.source in {RowRuleSource.ATTRIBUTE, RowRuleSource.TABLE}
                else None,
                fixed_values=rule.values if rule.source == RowRuleSource.FIXED else None,
                table_id=rule.table_id if rule.source == RowRuleSource.TABLE else None,
                table_match_column=rule.table_match_column
                if rule.source == RowRuleSource.TABLE
                else None,
                table_value_column=rule.table_value_column
                if rule.source == RowRuleSource.TABLE
                else None,
                position=position,
            )
        )
    for role_id in sorted(set(body.exempt_role_ids)):
        db.execute(insert(dataset_row_exempt).values(dataset_id=dataset.id, role_id=role_id))
    db.flush()
    audit(
        AuditAction.DATASET_SECURITY,
        principal.user,
        object_type=AuditObjectType.DATASET,
        object_id=dataset.id,
        object_name=dataset.name,
        detail={
            "row_security": body.row_security,
            "rules": len(body.rules),
            "aggregation_rules": len(body.aggregation_rules),
            "exempt_roles": sorted(set(body.exempt_role_ids)),
        },
    )
    log.info("seguridad_de_datos", dataset=dataset.name, reglas=len(body.rules))
    return _out(db, settings, principal, dataset_id)


@router.put(
    "/llm",
    response_model=SecurityOut,
    summary="Configurar el envío al LLM",
    description="Si los datos del dataset se pueden analizar con el LLM y qué columnas se "
    "enmascaran (sus valores nunca se envían).",
    responses={422: {"model": ErrorResponse}},
)
def put_llm_access(  # noqa: PLR0917 (ruta, cuerpo y dependencias)
    dataset_id: int,
    body: LlmAccessIn,
    db: SessionDep,
    settings: SettingsDep,
    principal: CurrentPrincipal,
    audit: AuditDep,
) -> SecurityOut:
    dataset, _ = _get(db, principal, dataset_id, ObjectPermission.EDIT)
    masked = list(dict.fromkeys(body.masked_columns))
    columns = {c.name for c in _columns(dataset, _current(db, dataset))}
    if columns and (unknown := set(masked) - columns):
        raise InvalidSecurityError(f"Columnas desconocidas: {', '.join(sorted(unknown))}")
    dataset.llm_allowed = body.allowed
    dataset.llm_masked_columns = masked or None
    db.flush()
    audit(
        AuditAction.DATASET_SECURITY,
        principal.user,
        object_type=AuditObjectType.DATASET,
        object_id=dataset.id,
        object_name=dataset.name,
        detail={"llm_allowed": body.allowed, "llm_masked_columns": masked},
    )
    log.info("envio_llm", dataset=dataset.name, permitido=body.allowed, enmascaradas=len(masked))
    return _out(db, settings, principal, dataset_id)
