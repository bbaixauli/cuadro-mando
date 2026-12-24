"""Configuración editable desde la administración (#98).

Parte de la configuración (políticas y límites) se gestiona en *Administración → Configuración*
y se guarda en ``app_config``, una fila ``settings.<grupo>`` por grupo con los valores fijados.
El entorno (``CM_*``) solo da el valor inicial:

- mientras un grupo no tiene fila, sus valores salen del entorno (o del valor por defecto);
- ``cuadro-mando-db upgrade`` crea la fila de cada grupo la primera vez, copiando los valores
  editables definidos en el entorno (:func:`seed`);
- desde entonces cada valor sale de la fila o, si no está, del valor por defecto. Las variables
  editables que sigan en el entorno se ignoran, con un aviso (:func:`ignored_env`).

Cada proceso (API, worker, planificador) combina el entorno con las filas en
:class:`SettingsProvider`, con una caché corta: los cambios llegan a todos sin reiniciar.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from apscheduler.triggers.cron import CronTrigger
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from cuadro_mando.config import Settings
from cuadro_mando.crypto import SecretBox, SecretDecryptionError, SecretsNotConfiguredError
from cuadro_mando.db.models import AppConfig

log = structlog.get_logger(__name__)

PREFIX = "settings."
CACHE_SECONDS = 10.0

#: Campos editables de cada grupo de ``Settings``, en el orden de la pantalla.
EDITABLE: dict[str, tuple[str, ...]] = {
    "auth": (
        "session_idle_minutes",
        "session_max_hours",
        "password_min_length",
        "password_min_classes",
        "max_failed_logins",
        "lockout_minutes",
        "api_token_max_days",
    ),
    "connections": (
        "test_timeout_seconds",
        "connect_timeout_seconds",
        "query_timeout_seconds",
        "max_rows",
        "pool_max_size",
        "pool_acquire_timeout_seconds",
        "schema_cache_seconds",
        "preview_rows",
        "preview_max_rows",
        "preview_timeout_seconds",
    ),
    "datasets": (
        "keep_snapshots",
        "retention_daily",
        "retention_weekly",
        "retention_monthly",
        "query_max_rows",
        "export_max_rows",
        "export_sync_max_rows",
        "export_ttl_hours",
    ),
    "tables": ("max_rows", "import_max_bytes"),
    "worker": (
        "timezone",
        "max_retries",
        "min_backoff_seconds",
        "max_backoff_seconds",
        "busy_retry_seconds",
    ),
    "audit": (
        "retention_days",
        "purge_cron",
        "api_calls",
        "export_max_rows",
        "dataset_days",
        "dataset_cron",
    ),
    # La CA va como PEM (ca_pem); la ruta (ca_file) sigue en el entorno.
    "ldap": (
        "enabled",
        "urls",
        "start_tls",
        "ca_pem",
        "tls_verify",
        "timeout_seconds",
        "bind_mode",
        "user_dn_template",
        "bind_dn",
        "bind_password",
        "user_search_base",
        "user_search_filter",
        "display_name_attribute",
        "email_attribute",
        "extra_attributes",
        "group_search_base",
        "group_filter",
        "group_member_attribute",
        "group_name_attribute",
        "nested_groups",
        "ad_matching_rule_in_chain",
        "required_group",
        "auto_create_users",
    ),
    "llm": (
        "enabled",
        "base_url",
        "api_key",
        "model",
        "model_sql",
        "model_dashboard",
        "model_analysis",
        "timeout_seconds",
        "max_tokens",
        "temperature",
        "proxy",
        "ca_pem",
        "tls_verify",
        "data_policy",
        "sample_rows",
        "component_rows",
        "example_values",
        "context_chars",
    ),
    "mail": (
        "enabled",
        "host",
        "port",
        "security",
        "username",
        "password",
        "from_address",
        "from_name",
        "ca_pem",
        "tls_verify",
        "timeout_seconds",
        "max_attachment_mb",
        "allowed_domains",
        "public_url",
        "link_days",
    ),
}

#: Campos secretos: se guardan cifrados con la clave maestra y la API nunca los devuelve.
SECRETS: dict[str, frozenset[str]] = {
    "ldap": frozenset({"bind_password"}),
    "llm": frozenset({"api_key"}),
    "mail": frozenset({"password"}),
}


class SettingsGroup(StrEnum):
    """Grupos editables (las claves de :data:`EDITABLE`)."""

    AUTH = "auth"
    CONNECTIONS = "connections"
    DATASETS = "datasets"
    TABLES = "tables"
    WORKER = "worker"
    AUDIT = "audit"
    LDAP = "ldap"
    LLM = "llm"
    MAIL = "mail"


Source = Literal["default", "env", "admin"]
Stored = dict[str, dict[str, Any]]


def env_var(group: str, name: str) -> str:
    return f"CM_{group.upper()}__{name.upper()}"


def group_model(group: str) -> type[BaseModel]:
    annotation = Settings.model_fields[group].annotation
    if not (isinstance(annotation, type) and issubclass(annotation, BaseModel)):
        raise TypeError(group)
    return annotation


def default_value(group: str, name: str) -> Any:
    return group_model(group).model_fields[name].get_default(call_default_factory=True)


def is_secret(group: str, name: str) -> bool:
    return name in SECRETS.get(group, frozenset())


def purpose(group: str, name: str) -> str:
    """Propósito del cifrado: un secreto no se puede descifrar como si fuera otro."""
    return f"settings.{group}.{name}"


def _plain(model: BaseModel, group: str, names: tuple[str, ...] | set[str]) -> dict[str, Any]:
    """Valores en JSON, con los secretos en claro (solo para comparar y cifrar)."""
    values = model.model_dump(mode="json", include=set(names))
    for name in set(names) & SECRETS.get(group, frozenset()):
        secret = getattr(model, name)
        values[name] = secret.get_secret_value() if secret is not None else None
    return values


def public_values(
    model: BaseModel, group: str, names: tuple[str, ...] | set[str]
) -> dict[str, Any]:
    """Valores en JSON con los secretos ocultos (``True`` si tienen valor, ``False`` si no)."""
    values = model.model_dump(mode="json", include=set(names))
    for name in set(names) & SECRETS.get(group, frozenset()):
        values[name] = getattr(model, name) is not None
    return values


class InvalidSettingsError(ValueError):
    """Valores que no pasan la validación; ``problems`` dice qué campo y por qué."""

    def __init__(self, problems: list[dict[str, str]]) -> None:
        super().__init__("; ".join(f"{p['field']}: {p['message']}" for p in problems))
        self.problems = problems


def _extra_checks(group: str, model: BaseModel) -> list[dict[str, str]]:
    """Reglas que los modelos de ``config.py`` no comprueban (allí solo se leen al arrancar)."""
    problems: list[dict[str, str]] = []
    values = model.model_dump()
    if group == "worker":
        try:
            ZoneInfo(values["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            problems.append({"field": "timezone", "message": "Zona horaria desconocida"})
        if values["min_backoff_seconds"] > values["max_backoff_seconds"]:
            problems.append(
                {
                    "field": "min_backoff_seconds",
                    "message": "No puede ser mayor que la espera máxima",
                }
            )
    if group == "audit":
        for name in ("purge_cron", "dataset_cron"):
            try:
                CronTrigger.from_crontab(values[name])
            except ValueError as exc:
                problems.append({"field": name, "message": f"Cron no válido: {exc}"})
    if group == "connections" and values["preview_rows"] > values["preview_max_rows"]:
        problems.append(
            {
                "field": "preview_rows",
                "message": "No puede ser mayor que el máximo de la vista previa",
            }
        )
    return problems


def _decrypt(group: str, row: dict[str, Any], box: SecretBox | None) -> dict[str, Any]:
    """La fila guardada con los secretos en claro."""
    plain = dict(row)
    for name in SECRETS.get(group, frozenset()) & set(row):
        token = row[name]
        if token is None:
            continue
        if box is None:
            raise InvalidSettingsError(
                [{"field": name, "message": "No se puede descifrar: falta la clave maestra"}]
            )
        try:
            plain[name] = box.decrypt(str(token), purpose(group, name))
        except (SecretsNotConfiguredError, SecretDecryptionError) as exc:
            raise InvalidSettingsError(
                [{"field": name, "message": f"No se puede descifrar: {exc}"}]
            ) from exc
    return plain


def _encrypt(group: str, plain: dict[str, Any], box: SecretBox | None) -> dict[str, Any]:
    """Valores en claro listos para guardar: los secretos, cifrados."""
    row = dict(plain)
    for name in SECRETS.get(group, frozenset()) & set(plain):
        if plain[name] is None:
            continue
        if box is None or not box.configured:
            raise InvalidSettingsError(
                [
                    {
                        "field": name,
                        "message": "Para guardar secretos hace falta la clave maestra "
                        "(CM_SECRETS__MASTER_KEY)",
                    }
                ]
            )
        row[name] = box.encrypt(str(plain[name]), purpose(group, name))
    return row


def _build(env: Settings, group: str, plain: dict[str, Any] | None) -> BaseModel:
    """El grupo a partir de valores en claro (``None``: el del entorno tal cual)."""
    current: BaseModel = getattr(env, group)
    if plain is None:
        return current
    data = current.model_dump()
    for name in EDITABLE[group]:
        data[name] = plain[name] if name in plain else default_value(group, name)
    try:
        model = group_model(group).model_validate(data)
    except ValidationError as exc:
        problems = [
            {
                "field": str(err["loc"][0]) if err["loc"] else "",
                "message": err["msg"].removeprefix("Value error, "),
            }
            for err in exc.errors()
        ]
        raise InvalidSettingsError(problems) from exc
    problems = _extra_checks(group, model)
    if problems:
        raise InvalidSettingsError(problems)
    return model


def build_group(
    env: Settings, group: str, row: dict[str, Any] | None, box: SecretBox | None = None
) -> BaseModel:
    """El grupo efectivo: lo no editable del entorno y lo editable de la fila (o por defecto).

    Sin fila, el grupo del entorno tal cual. Lanza :class:`InvalidSettingsError`.
    """
    return _build(env, group, None if row is None else _decrypt(group, row, box))


def effective(env: Settings, stored: Stored, box: SecretBox | None = None) -> Settings:
    """``env`` con los grupos guardados aplicados. Un grupo inválido se queda como en el entorno."""
    update: dict[str, BaseModel] = {}
    for group in EDITABLE:
        if group not in stored:
            continue
        try:
            update[group] = build_group(env, group, stored[group], box)
        except InvalidSettingsError as exc:
            log.error("configuracion_no_valida", grupo=group, error=str(exc))  # noqa: TRY400
    return env.model_copy(update=update) if update else env


# --- BBDD --------------------------------------------------------------------------------------


def load(db: Session) -> Stored:
    rows = db.scalars(select(AppConfig).where(AppConfig.name.startswith(PREFIX)))
    stored: Stored = {}
    for row in rows:
        group = row.name.removeprefix(PREFIX)
        if group in EDITABLE and isinstance(row.value, dict):
            stored[group] = dict(row.value)
    return stored


def _write(db: Session, group: str, values: dict[str, Any]) -> None:
    name = PREFIX + group
    row = db.get(AppConfig, name)
    if row is None:
        db.add(AppConfig(name=name, value=values, description=f"Configuración: {group}"))
    else:
        row.value = values
    db.flush()


def env_values(env: Settings, group: str) -> dict[str, Any]:
    """Valores editables del grupo definidos en el entorno (los secretos, en claro)."""
    current: BaseModel = getattr(env, group)
    return _plain(current, group, set(EDITABLE[group]) & current.model_fields_set)


@dataclass(frozen=True, slots=True)
class SeedResult:
    copied: dict[str, list[str]]
    """Variables copiadas por grupo (de los grupos creados ahora)."""
    skipped: dict[str, list[str]]
    """Grupos que no se han copiado porque tienen secretos y no hay clave maestra."""


def seed(db: Session, env: Settings, box: SecretBox | None = None) -> SeedResult:
    """Primera vez: crea la fila de cada grupo que no la tiene con los valores del entorno.

    Solo los grupos con alguna variable definida: los demás no tienen nada que copiar y siguen
    saliendo del entorno (sus valores por defecto). Así, un proceso que no ve todas las variables
    (p. ej. ``migrate`` con otro entorno) no fija valores por defecto: ese grupo sigue saliendo
    del entorno de cada proceso. Cada grupo va en su propio *savepoint*: si otro proceso lo crea a
    la vez, se deja el suyo.

    Un grupo con secretos en el entorno no se copia sin clave maestra (se perderían): sigue
    saliendo del entorno, y se copiará en un arranque posterior con la clave.
    """
    stored = load(db)
    result = SeedResult({}, {})
    for group in EDITABLE:
        if group in stored:
            continue
        values = env_values(env, group)
        if not values:
            continue
        try:
            row = _encrypt(group, values, box)
        except InvalidSettingsError:
            secrets = sorted(SECRETS.get(group, frozenset()) & set(values))
            result.skipped[group] = [env_var(group, name) for name in secrets]
            continue
        try:
            with db.begin_nested():
                _write(db, group, row)
        except IntegrityError:
            continue
        result.copied[group] = [env_var(group, name) for name in values]
    return result


def seed_and_audit(
    db: Session, env: Settings, box: SecretBox | None, *, username: str
) -> SeedResult:
    """:func:`seed` y, si copia algo, el evento ``settings.seed`` en la auditoría."""
    from cuadro_mando.audit import AuditAction, AuditContext, record  # noqa: PLC0415 (ciclo)

    result = seed(db, env, box)
    if result.copied:
        record(
            db,
            AuditAction.SETTINGS_SEED,
            AuditContext(),
            username=username,
            detail={"groups": result.copied},
        )
    return result


@dataclass(frozen=True, slots=True)
class Change:
    field: str
    before: Any
    after: Any
    """Valores en JSON; en los secretos, si tienen valor (``True``/``False``)."""


def _check_names(group: str, names: set[str]) -> None:
    unknown = sorted(names - set(EDITABLE[group]))
    if unknown:
        raise InvalidSettingsError(
            [{"field": name, "message": "No se puede cambiar aquí"} for name in unknown]
        )


@dataclass(frozen=True, slots=True)
class Draft:
    """El grupo como quedaría con unos cambios, sin guardar."""

    group: str
    before: BaseModel
    after: BaseModel
    plain: dict[str, Any]
    """Valores fijados en claro (los que irían en la fila)."""

    def changes(self) -> list[Change]:
        names = EDITABLE[self.group]
        before = _plain(self.before, self.group, names)
        after = _plain(self.after, self.group, names)
        shown_before = public_values(self.before, self.group, names)
        shown_after = public_values(self.after, self.group, names)
        return [Change(n, shown_before[n], shown_after[n]) for n in names if before[n] != after[n]]


def draft(
    db: Session,
    env: Settings,
    group: str,
    values: dict[str, Any],
    reset: list[str] | tuple[str, ...] = (),
    *,
    box: SecretBox | None = None,
) -> Draft:
    """Aplica ``values`` y ``reset`` a lo guardado y valida el grupo completo, sin guardar.

    Un secreto que no viene en ``values`` conserva su valor.
    """
    _check_names(group, set(values) | set(reset))
    row = load(db).get(group)
    before = build_group(env, group, row, box)
    plain = _decrypt(group, row, box) if row is not None else env_values(env, group)
    for name in reset:
        plain.pop(name, None)
    plain.update(values)
    after = _build(env, group, plain)
    return Draft(group, before, after, _plain(after, group, set(plain)))


def update(
    db: Session,
    env: Settings,
    group: str,
    values: dict[str, Any],
    reset: list[str] | tuple[str, ...] = (),
    *,
    box: SecretBox | None = None,
) -> list[Change]:
    """Fija ``values`` y devuelve a su valor por defecto los campos de ``reset``.

    Valida el grupo completo antes de guardar. Devuelve los cambios efectivos.
    """
    pending = draft(db, env, group, values, reset, box=box)
    _write(db, group, _encrypt(group, pending.plain, box))
    return pending.changes()


def reset_group(
    db: Session, env: Settings, group: str, box: SecretBox | None = None
) -> list[Change]:
    """Todos los campos del grupo a su valor por defecto (la fila queda vacía, no se borra)."""
    return update(db, env, group, {}, reset=EDITABLE[group], box=box)


def rotate(db: Session, box: SecretBox) -> int:
    """Vuelve a cifrar con la clave actual los secretos cifrados con otra. Devuelve cuántos."""
    rotated = 0
    for group, row in load(db).items():
        changed = dict(row)
        for name in SECRETS.get(group, frozenset()) & set(row):
            token = row[name]
            if token is not None and box.needs_rotation(str(token)):
                plain = box.decrypt(str(token), purpose(group, name))
                changed[name] = box.encrypt(plain, purpose(group, name))
                rotated += 1
        if changed != row:
            _write(db, group, changed)
    return rotated


def secret_tokens(db: Session) -> list[tuple[str, str]]:
    """Secretos guardados: ``(propósito, texto cifrado)`` (para el estado del cifrado)."""
    return [
        (purpose(group, name), str(row[name]))
        for group, row in load(db).items()
        for name in sorted(SECRETS.get(group, frozenset()) & set(row))
        if row[name] is not None
    ]


# --- Origen de cada valor y avisos --------------------------------------------------------------


def source(env: Settings, stored: Stored, group: str, name: str) -> Source:
    row = stored.get(group)
    if row is None:
        current: BaseModel = getattr(env, group)
        return "env" if name in current.model_fields_set else "default"
    return "admin" if name in row else "default"


@dataclass(frozen=True, slots=True)
class IgnoredEnv:
    """Variable editable que sigue en el entorno con otro valor: manda la administración."""

    variable: str
    group: str
    field: str


def ignored_env(env: Settings, stored: Stored, box: SecretBox | None = None) -> list[IgnoredEnv]:
    found: list[IgnoredEnv] = []
    for group in EDITABLE:
        row = stored.get(group)
        if row is None:
            continue
        env_set = env_values(env, group)
        try:
            current = _plain(build_group(env, group, row, box), group, set(env_set))
        except InvalidSettingsError:
            continue
        found.extend(
            IgnoredEnv(env_var(group, name), group, name)
            for name, value in env_set.items()
            if current[name] != value
        )
    return found


# --- Proveedor por proceso ----------------------------------------------------------------------


def _box(env: Settings) -> SecretBox | None:
    try:
        return SecretBox.from_settings(env.secrets)
    except Exception:  # una clave mal escrita la avisa el estado del sistema
        return None


SessionMaker = Callable[[], AbstractContextManager[Session]]


class SettingsProvider:
    """Configuración efectiva de un proceso: entorno + filas ``settings.*``, en caché.

    ``sessions`` abre una sesión de la BBDD interna; sin ella (herramientas sin BBDD) se usa el
    entorno. Si la BBDD falla, se sigue con lo último que se leyó.
    """

    def __init__(
        self,
        env: Settings,
        sessions: SessionMaker | None = None,
        *,
        ttl: float = CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.env = env
        self.box = _box(env)
        self._sessions = sessions
        self._ttl = ttl
        self._clock = clock
        self._lock = threading.Lock()
        self._stored: Stored | None = None
        self._current = env
        self._loaded_at = float("-inf")
        self._listeners: list[Callable[[Settings], None]] = []

    def on_change(self, listener: Callable[[Settings], None]) -> None:
        """``listener`` se llama con la configuración nueva cada vez que cambia."""
        self._listeners.append(listener)

    def invalidate(self) -> None:
        """La siguiente lectura va a la BBDD (tras guardar en este proceso)."""
        with self._lock:
            self._loaded_at = float("-inf")

    @property
    def stored(self) -> Stored:
        self.current()
        return dict(self._stored or {})

    def current(self) -> Settings:
        if self._sessions is None:
            return self.env
        with self._lock:
            now = self._clock()
            if now - self._loaded_at < self._ttl:
                return self._current
            self._loaded_at = now
            try:
                with self._sessions() as db:
                    stored = load(db)
            except Exception as exc:
                log.warning("configuracion_no_leida", error=str(exc))
                return self._current
            if stored == self._stored:
                return self._current
            self._stored = stored
            self._current = effective(self.env, stored, self.box)
            current = self._current
        for listener in self._listeners:
            try:
                listener(current)
            except Exception:
                log.exception("configuracion_aviso_cambio")
        return current
