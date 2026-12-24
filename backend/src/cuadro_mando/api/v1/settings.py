"""Configuración editable desde la administración (#98)."""

from __future__ import annotations

from enum import Enum
from http import HTTPStatus
from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, Request
from ldap3.core.exceptions import LDAPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from cuadro_mando import runtime_settings as rs
from cuadro_mando.api.deps import SessionDep
from cuadro_mando.api.errors import AppError
from cuadro_mando.api.v1.ldap import (
    LdapTest,
    LdapTestResult,
    audit_ldap_test,
    normalized,
    run_ldap_test,
)
from cuadro_mando.api.v1.llm import LlmTestResult, run_llm_test
from cuadro_mando.api.v1.schemas import StepOut
from cuadro_mando.audit import AuditAction, AuditDep, AuditResult
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.ldap import LdapAuthenticator, LdapUnavailableError
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.config import LdapSettings, LlmSettings, MailSettings, Settings
from cuadro_mando.crypto import SecretBox
from cuadro_mando.db.models.user import AuthSource
from cuadro_mando.deliveries.mail import diagnose_mail
from cuadro_mando.diagnostics.llm import list_models

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/settings", tags=["configuración"])

SettingsAdmin = Annotated[Principal, require(Permission.SETTINGS_MANAGE)]


class InvalidSettingsAppError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_settings"


class FieldSpec(BaseModel):
    """Tipo y límites del valor, para el formulario."""

    kind: Literal["integer", "number", "boolean", "string", "choice", "list", "secret"]
    minimum: float | None = None
    maximum: float | None = None
    exclusive_minimum: float | None = None
    options: list[str] | None = None
    nullable: bool = False
    multiline: bool = Field(default=False, description="Texto largo (p. ej. un certificado PEM).")


class SettingOut(BaseModel):
    name: str
    env_var: str = Field(description="Variable de entorno equivalente (para copiar la inicial).")
    description: str
    value: Any = Field(description="Valor efectivo; en los secretos, siempre null.")
    default: Any
    secret: bool = Field(default=False, description="Se guarda cifrado y no se devuelve.")
    is_set: bool | None = Field(default=None, description="En los secretos: si tiene valor.")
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


class WouldLockOutError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "would_lock_out"


class SettingsUpdate(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict, description="Campos que se fijan.")
    reset: list[str] = Field(
        default_factory=list, description="Campos que vuelven a su valor por defecto."
    )


class SettingsSave(SettingsUpdate):
    force: bool = Field(
        default=False,
        description="Guardar aunque el usuario (de LDAP) pueda quedarse sin poder entrar.",
    )


class LdapDraftTest(SettingsUpdate, LdapTest):
    """Valores sin guardar con los que probar, y opcionalmente un usuario."""


class MailDraftTest(SettingsUpdate):
    """Valores sin guardar con los que probar y, opcionalmente, a quién enviar la prueba."""

    to: str | None = Field(
        default=None,
        max_length=254,
        description="Dirección a la que enviar un correo de prueba; vacía, solo se conecta.",
    )


class MailTestResult(BaseModel):
    ok: bool
    duration_ms: int
    steps: list[StepOut]


class ModelOut(BaseModel):
    id: str
    max_input_tokens: int | None
    max_output_tokens: int | None


class ServerModelsOut(BaseModel):
    models: list[ModelOut]
    error: str | None = Field(description="Si no se han podido obtener, por qué.")
    hint: str | None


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
    if rs.is_secret(group, name):
        return FieldSpec(kind="secret", nullable=True)
    kind: Literal["integer", "number", "boolean", "string", "list"]
    if getattr(base, "__origin__", None) is list or base is list:
        kind = "list"
    elif base is bool:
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
        multiline=name.endswith("_pem"),
    )


_TITLES = {
    rs.SettingsGroup.AUTH: "Autenticación y sesiones",
    rs.SettingsGroup.LDAP: "LDAP / Active Directory",
    rs.SettingsGroup.LLM: "LLM",
    rs.SettingsGroup.CONNECTIONS: "Conexiones",
    rs.SettingsGroup.DATASETS: "Datasets y descargas",
    rs.SettingsGroup.TABLES: "Tablas internas",
    rs.SettingsGroup.WORKER: "Planificador",
    rs.SettingsGroup.AUDIT: "Auditoría",
    rs.SettingsGroup.MAIL: "Correo",
}


def _title(group: str) -> str:
    """Título corto (el de la pestaña)."""
    return _TITLES.get(rs.SettingsGroup(group), group)


def _group_out(
    env: Settings, stored: rs.Stored, group: rs.SettingsGroup, box: SecretBox | None
) -> SettingsGroupOut:
    names = rs.EDITABLE[group]
    try:
        model = rs.build_group(env, group, stored.get(group), box)
    except rs.InvalidSettingsError:
        model = getattr(env, group)
    values = rs.public_values(model, group, names)
    defaults = rs.public_values(rs.group_model(group)(), group, names)
    only: rs.Stored = {group.value: stored[group]} if group in stored else {}
    ignored = {i.field for i in rs.ignored_env(env, only, box)}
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
                value=None if rs.is_secret(group, name) else values[name],
                default=None if rs.is_secret(group, name) else defaults[name],
                secret=rs.is_secret(group, name),
                is_set=values[name] if rs.is_secret(group, name) else None,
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


def _box(request: Request) -> SecretBox | None:
    box: SecretBox | None = getattr(request.app.state, "secret_box", None)
    return box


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
    env, stored, box = _env(request), rs.load(db), _box(request)
    return [_group_out(env, stored, group, box) for group in _TITLES]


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
    body: SettingsSave,
    request: Request,
    db: SessionDep,
    audit: AuditDep,
    principal: SettingsAdmin,
) -> SettingsGroupOut:
    env, box = _env(request), _box(request)
    if group == rs.SettingsGroup.LDAP and not body.force:
        _check_lockout(principal, _draft(db, env, group, body, box))
    try:
        changes = rs.update(db, env, group, body.values, body.reset, box=box)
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
    return _group_out(env, rs.load(db), group, box)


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
    env, box = _env(request), _box(request)
    try:
        changes = rs.reset_group(db, env, group, box)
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
    return _group_out(env, rs.load(db), group, box)


def _draft(
    db: Session, env: Settings, group: rs.SettingsGroup, body: SettingsUpdate, box: SecretBox | None
) -> rs.Draft:
    try:
        return rs.draft(db, env, group, body.values, body.reset, box=box)
    except rs.InvalidSettingsError as exc:
        raise InvalidSettingsAppError(
            "Algunos valores no son válidos", detail=exc.problems
        ) from exc


_LOGIN_FIELDS = (
    "enabled",
    "urls",
    "bind_mode",
    "bind_dn",
    "bind_password",
    "user_dn_template",
    "user_search_base",
    "user_search_filter",
    "group_search_base",
    "group_filter",
    "group_member_attribute",
    "group_name_attribute",
    "nested_groups",
    "ad_matching_rule_in_chain",
    "required_group",
)


def _check_lockout(principal: Principal, pending: rs.Draft) -> None:
    """Un usuario de LDAP no puede guardar una configuración con la que no podría entrar."""
    if principal.user.auth_source != AuthSource.LDAP or principal.impersonator is not None:
        return
    before, after = pending.before, pending.after
    if not isinstance(before, LdapSettings) or not isinstance(after, LdapSettings):
        return
    if all(getattr(before, f) == getattr(after, f) for f in _LOGIN_FIELDS):
        return
    username = principal.user.username
    if not after.enabled:
        raise WouldLockOutError(
            "Entras con LDAP: si lo desactivas no podrás volver a entrar. Hazlo con un usuario "
            "local o marca «Guardar de todas formas».",
            detail={"reason": "disabled"},
        )
    if not after.required_group:
        return
    try:
        user = LdapAuthenticator(after).lookup(username)
    except (RuntimeError, LdapUnavailableError, LDAPException):
        # Sin cuenta de servicio o sin servidor no se puede comprobar: se deja guardar.
        log.info("configuracion_ldap_sin_comprobar_acceso", username=username)
        return
    if user is None:
        raise WouldLockOutError(
            f"Con estos valores no se encuentra a «{username}» en el directorio: no podrías "
            "volver a entrar.",
            detail={"reason": "not_found"},
        )
    if not user.in_group(after.required_group):
        raise WouldLockOutError(
            f"No perteneces al grupo requerido «{after.required_group}»: no podrías volver a "
            "entrar.",
            detail={"reason": "required_group"},
        )


@router.post(
    "/ldap/test",
    response_model=LdapTestResult,
    summary="Probar LDAP con valores sin guardar",
    description=(
        "Como ``POST /ldap/test``, pero con la configuración que quedaría al aplicar `values` y "
        "`reset` (sin guardarla). Los secretos que no vengan conservan el valor guardado."
    ),
)
def test_ldap_draft(
    body: LdapDraftTest,
    request: Request,
    db: SessionDep,
    audit: AuditDep,
    principal: SettingsAdmin,
) -> LdapTestResult:
    pending = _draft(db, _env(request), rs.SettingsGroup.LDAP, body, _box(request))
    settings = pending.after
    if not isinstance(settings, LdapSettings):  # pragma: no cover
        raise TypeError(settings)
    username, password = normalized(body)
    result = run_ldap_test(db, settings, username, password)
    audit_ldap_test(audit, principal, result, username, draft=True)
    return result


@router.post(
    "/llm/test",
    response_model=LlmTestResult,
    summary="Probar el LLM con valores sin guardar",
    description=(
        "Como ``POST /llm/test``, pero con la configuración que quedaría al aplicar `values` y "
        "`reset` (sin guardarla). Los secretos que no vengan conservan el valor guardado."
    ),
)
def test_llm_draft(
    body: SettingsUpdate,
    request: Request,
    db: SessionDep,
    audit: AuditDep,
    principal: SettingsAdmin,
) -> LlmTestResult:
    settings = _llm_draft(db, request, body)
    return run_llm_test(settings, audit, principal, draft=True)


@router.post(
    "/llm/models",
    response_model=ServerModelsOut,
    summary="Modelos del servidor LLM",
    description=(
        "Modelos que el servidor ofrece a la clave (``GET /v1/models``), con sus límites si es "
        "LiteLLM (``/model/info``), usando la configuración que quedaría con `values` y `reset`. "
        "Si no se pueden obtener, `error` y `hint` dicen por qué."
    ),
)
def llm_models(
    body: SettingsUpdate, request: Request, db: SessionDep, _: SettingsAdmin
) -> ServerModelsOut:
    settings = _llm_draft(db, request, body)
    found = list_models(settings)
    return ServerModelsOut(
        models=[
            ModelOut(
                id=m.name,
                max_input_tokens=m.max_input_tokens,
                max_output_tokens=m.max_output_tokens,
            )
            for m in found.models
        ],
        error=found.error,
        hint=found.hint,
    )


def _llm_draft(db: Session, request: Request, body: SettingsUpdate) -> LlmSettings:
    settings = _draft(db, _env(request), rs.SettingsGroup.LLM, body, _box(request)).after
    if not isinstance(settings, LlmSettings):  # pragma: no cover
        raise TypeError(settings)
    return settings


def _change(change: rs.Change) -> dict[str, Any]:
    return {"field": change.field, "before": change.before, "after": change.after}


@router.post(
    "/mail/test",
    response_model=MailTestResult,
    summary="Probar el correo con valores sin guardar",
    description=(
        "Revisa por pasos la configuración que quedaría al aplicar `values` y `reset` (sin "
        "guardarla): DNS, TCP, TLS o STARTTLS, el inicio de sesión y, con `to`, el envío de un "
        "correo de prueba. Los secretos que no vengan conservan el valor guardado."
    ),
)
def test_mail_draft(
    body: MailDraftTest,
    request: Request,
    db: SessionDep,
    audit: AuditDep,
    principal: SettingsAdmin,
) -> MailTestResult:
    settings = _draft(db, _env(request), rs.SettingsGroup.MAIL, body, _box(request)).after
    if not isinstance(settings, MailSettings):  # pragma: no cover
        raise TypeError(settings)
    to = body.to.strip() if body.to and body.to.strip() else None
    diagnosis = diagnose_mail(settings, to)
    failed = diagnosis.failure
    audit(
        AuditAction.SETTINGS_TEST,
        principal.user,
        result=AuditResult.FAILURE if failed else AuditResult.SUCCESS,
        detail={
            "group": rs.SettingsGroup.MAIL.value,
            "host": settings.host,
            "to": to,
            "step": failed.key if failed else None,
            "error": failed.message if failed else None,
        },
    )
    return MailTestResult(
        ok=diagnosis.ok,
        duration_ms=diagnosis.duration_ms,
        steps=[StepOut.of(step) for step in diagnosis.steps],
    )
