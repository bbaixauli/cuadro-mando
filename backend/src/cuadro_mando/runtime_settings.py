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
from sqlalchemy.orm import Session

from cuadro_mando.config import Settings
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
}


class SettingsGroup(StrEnum):
    """Grupos editables (las claves de :data:`EDITABLE`)."""

    AUTH = "auth"
    CONNECTIONS = "connections"
    DATASETS = "datasets"
    TABLES = "tables"
    WORKER = "worker"
    AUDIT = "audit"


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


def _json(model: BaseModel, names: tuple[str, ...] | set[str]) -> dict[str, Any]:
    return model.model_dump(mode="json", include=set(names))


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


def build_group(env: Settings, group: str, row: dict[str, Any] | None) -> BaseModel:
    """El grupo efectivo: lo no editable del entorno y lo editable de la fila (o por defecto).

    Sin fila, el grupo del entorno tal cual. Lanza :class:`InvalidSettingsError`.
    """
    current: BaseModel = getattr(env, group)
    if row is None:
        return current
    data = current.model_dump()
    for name in EDITABLE[group]:
        data[name] = row[name] if name in row else default_value(group, name)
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


def effective(env: Settings, stored: Stored) -> Settings:
    """``env`` con los grupos guardados aplicados. Un grupo inválido se queda como en el entorno."""
    update: dict[str, BaseModel] = {}
    for group in EDITABLE:
        if group not in stored:
            continue
        try:
            update[group] = build_group(env, group, stored[group])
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
    """Valores editables del grupo definidos en el entorno."""
    current: BaseModel = getattr(env, group)
    names = set(EDITABLE[group]) & current.model_fields_set
    return _json(current, names)


def seed(db: Session, env: Settings) -> dict[str, list[str]]:
    """Primera vez: crea la fila de cada grupo que no la tiene con los valores del entorno.

    Devuelve las variables copiadas por grupo (solo de los grupos creados ahora).
    """
    stored = load(db)
    copied: dict[str, list[str]] = {}
    for group in EDITABLE:
        if group in stored:
            continue
        values = env_values(env, group)
        _write(db, group, values)
        copied[group] = [env_var(group, name) for name in values]
    return copied


@dataclass(frozen=True, slots=True)
class Change:
    field: str
    before: Any
    after: Any


def update(
    db: Session,
    env: Settings,
    group: str,
    values: dict[str, Any],
    reset: list[str] | tuple[str, ...] = (),
) -> list[Change]:
    """Fija ``values`` y devuelve a su valor por defecto los campos de ``reset``.

    Valida el grupo completo antes de guardar. Devuelve los cambios efectivos.
    """
    unknown = sorted((set(values) | set(reset)) - set(EDITABLE[group]))
    if unknown:
        raise InvalidSettingsError(
            [{"field": name, "message": "No se puede cambiar aquí"} for name in unknown]
        )
    stored = load(db)
    row = stored.get(group)
    before_model = build_group(env, group, row)
    new_row = dict(row) if row is not None else env_values(env, group)
    for name in reset:
        new_row.pop(name, None)
    new_row.update(values)
    after_model = build_group(env, group, new_row)
    # Se guardan normalizados (tipos y formato JSON del modelo).
    new_row = _json(after_model, set(new_row))
    _write(db, group, new_row)
    before, after = _json(before_model, EDITABLE[group]), _json(after_model, EDITABLE[group])
    return [Change(n, before[n], after[n]) for n in EDITABLE[group] if before[n] != after[n]]


def reset_group(db: Session, env: Settings, group: str) -> list[Change]:
    """Todos los campos del grupo a su valor por defecto (la fila queda vacía, no se borra)."""
    return update(db, env, group, {}, reset=EDITABLE[group])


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


def ignored_env(env: Settings, stored: Stored) -> list[IgnoredEnv]:
    found: list[IgnoredEnv] = []
    for group in EDITABLE:
        row = stored.get(group)
        if row is None:
            continue
        env_set = env_values(env, group)
        try:
            current = _json(build_group(env, group, row), set(env_set))
        except InvalidSettingsError:
            continue
        found.extend(
            IgnoredEnv(env_var(group, name), group, name)
            for name, value in env_set.items()
            if current[name] != value
        )
    return found


# --- Proveedor por proceso ----------------------------------------------------------------------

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
            self._current = effective(self.env, stored)
            current = self._current
        for listener in self._listeners:
            try:
                listener(current)
            except Exception:
                log.exception("configuracion_aviso_cambio")
        return current
