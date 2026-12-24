"""Configuración editable desde la administración (#98)."""

from __future__ import annotations

from enum import Enum
from http import HTTPStatus
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from cuadro_mando import runtime_settings as rs
from cuadro_mando.api.deps import SessionDep
from cuadro_mando.api.errors import AppError
from cuadro_mando.audit import AuditAction, AuditDep
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.config import Settings

router = APIRouter(prefix="/settings", tags=["configuración"])

SettingsAdmin = Annotated[Principal, require(Permission.SETTINGS_MANAGE)]


class InvalidSettingsAppError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_settings"


class FieldSpec(BaseModel):
    """Tipo y límites del valor, para el formulario."""

    kind: Literal["integer", "number", "boolean", "string", "choice"]
    minimum: float | None = None
    maximum: float | None = None
    exclusive_minimum: float | None = None
    options: list[str] | None = None
    nullable: bool = False


class SettingOut(BaseModel):
    name: str
    env_var: str = Field(description="Variable de entorno equivalente (para copiar la inicial).")
    description: str
    value: Any
    default: Any
    source: rs.Source = Field(
        description="default: valor por defecto; admin: fijado en la administración; env: del "
        "entorno (solo mientras el grupo no se ha copiado a la BBDD)."
    )
    env_ignored: bool = Field(
        description="La variable sigue en el entorno con otro valor, pero manda la administración."
    )
    spec: FieldSpec


class SettingsGroupOut(BaseModel):
    group: rs.SettingsGroup
    title: str
    stored: bool = Field(description="Si el grupo ya está en la BBDD (copiado o cambiado).")
    fields: list[SettingOut]


class SettingsUpdate(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict, description="Campos que se fijan.")
    reset: list[str] = Field(
        default_factory=list, description="Campos que vuelven a su valor por defecto."
    )


def _spec(group: str, name: str) -> FieldSpec:
    info = rs.group_model(group).model_fields[name]
    annotation = info.annotation
    args = getattr(annotation, "__args__", None)
    nullable = bool(args and type(None) in args)
    base = next((a for a in args if a is not type(None)), annotation) if args else annotation
    limits: dict[str, float] = {}
    for meta in info.metadata:
        for attr, key in (("ge", "minimum"), ("le", "maximum"), ("gt", "exclusive_minimum")):
            value = getattr(meta, attr, None)
            if value is not None:
                limits[key] = value
    if isinstance(base, type) and issubclass(base, Enum):
        return FieldSpec(kind="choice", options=[e.value for e in base], nullable=nullable)
    kind: Literal["integer", "number", "boolean", "string"]
    if base is bool:
        kind = "boolean"
    elif base is int:
        kind = "integer"
    elif base is float:
        kind = "number"
    else:
        kind = "string"
    return FieldSpec(
        kind=kind,
        nullable=nullable,
        minimum=limits.get("minimum"),
        maximum=limits.get("maximum"),
        exclusive_minimum=limits.get("exclusive_minimum"),
    )


def _title(group: str) -> str:
    doc = rs.group_model(group).__doc__ or group
    return doc.strip().splitlines()[0].rstrip(".")


def _group_out(env: Settings, stored: rs.Stored, group: rs.SettingsGroup) -> SettingsGroupOut:
    names = rs.EDITABLE[group]
    try:
        model = rs.build_group(env, group, stored.get(group))
    except rs.InvalidSettingsError:
        model = getattr(env, group)
    values = model.model_dump(mode="json", include=set(names))
    defaults = rs.group_model(group)().model_dump(mode="json", include=set(names))
    ignored = {
        i.field for i in rs.ignored_env(env, {group: stored[group]} if group in stored else {})
    }
    fields = rs.group_model(group).model_fields
    return SettingsGroupOut(
        group=group,
        title=_title(group),
        stored=group in stored,
        fields=[
            SettingOut(
                name=name,
                env_var=rs.env_var(group, name),
                description=fields[name].description or "",
                value=values[name],
                default=defaults[name],
                source=rs.source(env, stored, group, name),
                env_ignored=name in ignored,
                spec=_spec(group, name),
            )
            for name in names
        ],
    )


def _env(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _changed(request: Request) -> None:
    provider: rs.SettingsProvider | None = getattr(request.app.state, "settings_provider", None)
    if provider is not None:
        provider.invalidate()


@router.get(
    "",
    response_model=list[SettingsGroupOut],
    summary="Configuración editable",
    description="Cada grupo con sus valores efectivos, el valor por defecto y de dónde sale.",
)
def list_settings(request: Request, db: SessionDep, _: SettingsAdmin) -> list[SettingsGroupOut]:
    env, stored = _env(request), rs.load(db)
    return [_group_out(env, stored, group) for group in rs.SettingsGroup]


@router.put(
    "/{group}",
    response_model=SettingsGroupOut,
    summary="Cambiar la configuración de un grupo",
    description=(
        "Fija los valores de `values` y devuelve a su valor por defecto los de `reset`. Se valida "
        "el grupo completo; si algo no vale, 422 `invalid_settings` con los campos en `detail`. "
        "Los demás procesos lo aplican en 10 s como mucho."
    ),
)
def update_settings(  # noqa: PLR0917 (dependencias de FastAPI)
    group: rs.SettingsGroup,
    body: SettingsUpdate,
    request: Request,
    db: SessionDep,
    audit: AuditDep,
    principal: SettingsAdmin,
) -> SettingsGroupOut:
    env = _env(request)
    try:
        changes = rs.update(db, env, group, body.values, body.reset)
    except rs.InvalidSettingsError as exc:
        raise InvalidSettingsAppError(
            "Algunos valores no son válidos", detail=exc.problems
        ) from exc
    if changes:
        audit(
            AuditAction.SETTINGS_UPDATE,
            principal.user,
            detail={"group": group.value, "changes": [_change(c) for c in changes]},
        )
    _changed(request)
    return _group_out(env, rs.load(db), group)


@router.delete(
    "/{group}",
    response_model=SettingsGroupOut,
    summary="Restablecer un grupo",
    description="Todos los campos del grupo vuelven a su valor por defecto (no al del entorno).",
)
def reset_settings(
    group: rs.SettingsGroup,
    request: Request,
    db: SessionDep,
    audit: AuditDep,
    principal: SettingsAdmin,
) -> SettingsGroupOut:
    env = _env(request)
    try:
        changes = rs.reset_group(db, env, group)
    except rs.InvalidSettingsError as exc:
        raise InvalidSettingsAppError(
            "Con los valores por defecto el grupo no es válido", detail=exc.problems
        ) from exc
    audit(
        AuditAction.SETTINGS_RESET,
        principal.user,
        detail={"group": group.value, "changes": [_change(c) for c in changes]},
    )
    _changed(request)
    return _group_out(env, rs.load(db), group)


def _change(change: rs.Change) -> dict[str, Any]:
    return {"field": change.field, "before": change.before, "after": change.after}
