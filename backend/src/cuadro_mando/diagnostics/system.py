"""Estado del sistema: todos los diagnósticos a la vez (página de estado y ``cuadro-mando-diag``).

Cada apartado es un diagnóstico independiente (el fallo de uno no detiene los demás) y se
ejecutan en paralelo: los que dependen de la red pueden tardar hasta su tiempo máximo.

- Aplicación: BBDD interna (y migraciones), almacenamiento de datasets, clave maestra, Redis,
  workers y planificador.
- Integraciones: LDAP y LLM, si están activados.
- Fuentes de datos: cada conexión activa (con su credencial).
"""

from __future__ import annotations

import shutil
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum

import redis
import sqlalchemy as sa
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, func, select, true
from sqlalchemy.orm import Session, sessionmaker

from cuadro_mando import runtime_settings
from cuadro_mando.config import Settings, StorageBackend
from cuadro_mando.connections import PASSWORD_PURPOSE, connection_params, rest_source_for
from cuadro_mando.connectors import ConnectionParams
from cuadro_mando.connectors.errors import describe
from cuadro_mando.connectors.rest import RestSource
from cuadro_mando.crypto import SecretBox
from cuadro_mando.datasets.storage import Storage, storage_from_settings
from cuadro_mando.db.migrate import alembic_config
from cuadro_mando.db.models import (
    DbConnection,
    DbCredential,
    DeliveryKind,
    DeliveryTarget,
    QuerySchedule,
    ServerEngine,
)
from cuadro_mando.deliveries import targets
from cuadro_mando.diagnostics import Diagnosis, Done, Step, StepFailed, StepStatus
from cuadro_mando.diagnostics.catalog import Kind
from cuadro_mando.diagnostics.databases import diagnose_connection
from cuadro_mando.diagnostics.ldap import diagnose_ldap
from cuadro_mando.diagnostics.llm import diagnose_llm
from cuadro_mando.diagnostics.rest import probe_rest
from cuadro_mando.jobs import heartbeat

LOW_DISK_BYTES = 1024**3
LOW_DISK_RATIO = 0.05
MAX_PARALLEL = 8


class Group(StrEnum):
    APP = "app"
    INTEGRATIONS = "integrations"
    SOURCES = "sources"
    TARGETS = "targets"


@dataclass(slots=True)
class Section:
    key: str
    title: str
    group: Group
    steps: list[Step] = field(default_factory=list)
    disabled: str | None = None
    """Motivo si el apartado no aplica (p. ej. LDAP desactivado)."""

    @property
    def ok(self) -> bool:
        return all(s.status != StepStatus.FAILED for s in self.steps)

    @property
    def status(self) -> StepStatus:
        if self.disabled is not None:
            return StepStatus.SKIPPED
        statuses = {s.status for s in self.steps}
        for status in (StepStatus.FAILED, StepStatus.WARNING):
            if status in statuses:
                return status
        return StepStatus.OK

    @property
    def duration_ms(self) -> int:
        return sum(s.duration_ms for s in self.steps)


@dataclass(slots=True)
class SystemStatus:
    sections: list[Section]
    duration_ms: int

    @property
    def ok(self) -> bool:
        return all(s.ok for s in self.sections)


@dataclass(frozen=True, slots=True)
class SystemDeps:
    settings: Settings
    engine: Engine
    redis: redis.Redis
    storage: Storage | None = None
    """``None``: se crea al comprobarlo (así la CLI muestra el error de configuración)."""
    box: SecretBox | None = None
    env: Settings | None = None
    """La configuración del entorno, para avisar de las variables que ya no mandan (#98)."""

    def get_storage(self) -> Storage:
        return self.storage or storage_from_settings(self.settings.storage)

    def get_box(self) -> SecretBox:
        return self.box or SecretBox.from_settings(self.settings.secrets)

    @property
    def sessions(self) -> sessionmaker[Session]:
        return sessionmaker(self.engine, expire_on_commit=False)


# --- Aplicación ----------------------------------------------------------------------------


def _settings(deps: SystemDeps) -> Section:
    d = Diagnosis(Kind.NETWORK)

    def check() -> Done:
        with deps.sessions() as db:
            stored = runtime_settings.load(db)
        fixed = sum(len(values) for values in stored.values())
        ignored = runtime_settings.ignored_env(deps.env or deps.settings, stored, deps.get_box())
        pending = [g for g in runtime_settings.EDITABLE if g not in stored]
        message = f"{fixed} valores fijados en la administración."
        if pending:
            message += f" Sin copiar aún del entorno: {', '.join(pending)}."
        warning = None
        if ignored:
            names = ", ".join(i.variable for i in ignored)
            warning = (
                f"Están en el entorno, pero manda la administración: {names}. Cámbialos en "
                "Administración → Configuración y quítalos del entorno."
            )
        return Done(message, warning=warning)

    d.run("admin", "Configuración de la administración", check)
    return Section("settings", "Configuración", Group.APP, d.steps)


def _database(deps: SystemDeps) -> Section:
    engine = deps.engine
    kind = Kind.ORACLE if engine.dialect.name == "oracle" else Kind.POSTGRESQL
    d = Diagnosis(kind)

    def connect() -> Done:
        with engine.connect() as conn:
            conn.execute(sa.select(sa.literal(1))).scalar_one()
            version = engine.dialect.server_version_info
        shown = ".".join(str(v) for v in version or ())
        return Done(f"{engine.dialect.name} {shown} en {engine.url.host or 'local'}.")

    def migrations() -> Done:
        with engine.connect() as conn:
            current = set(MigrationContext.configure(conn).get_current_heads())
            heads = set(ScriptDirectory.from_config(alembic_config(conn)).get_heads())
        if current == heads:
            return Done(f"Al día ({', '.join(sorted(heads))}).")
        raise StepFailed(
            f"La BBDD está en {', '.join(sorted(current)) or 'ninguna'}; la aplicación espera "
            f"{', '.join(sorted(heads))}.",
            "Ejecuta las migraciones: docker compose run --rm migrate (o cuadro-mando-db upgrade).",
            code="BBDD-migraciones",
        )

    d.run("connect", "Conexión", connect)
    d.run("migrations", "Migraciones", migrations)
    return Section("database", "BBDD interna", Group.APP, d.steps)


def _storage(deps: SystemDeps) -> Section:
    d = Diagnosis(Kind.NETWORK)
    s = deps.settings.storage

    def write() -> Done:
        name = f".cm-diagnostico-{uuid.uuid4().hex}"
        storage = deps.get_storage()
        with storage.open_output(name) as out:
            out.write(b"ok")
        try:
            if not storage.exists(name):
                raise StepFailed("Se escribe, pero el fichero no aparece después.")
        finally:
            storage.delete(name)
        where = (
            str(s.path.resolve())
            if s.backend == StorageBackend.LOCAL
            else f"s3://{s.s3_bucket}/{s.s3_prefix}"
        )
        return Done(f"Se puede escribir y leer en {where}.")

    d.run("write", "Escritura", write)
    if s.backend == StorageBackend.LOCAL and not d.stopped:
        d.run("disk", "Espacio libre", lambda: _disk(deps))
    return Section("storage", "Almacenamiento de datasets", Group.APP, d.steps)


def _disk(deps: SystemDeps) -> Done:
    usage = shutil.disk_usage(deps.settings.storage.path.resolve())
    free_gb = usage.free / 1024**3
    message = f"{free_gb:.1f} GB libres de {usage.total / 1024**3:.1f} GB."
    low = usage.free < LOW_DISK_BYTES or usage.free < usage.total * LOW_DISK_RATIO
    return Done(
        message,
        warning="Queda poco espacio: los datasets nuevos pueden fallar al guardarse."
        if low
        else None,
    )


def _secrets(deps: SystemDeps) -> Section:
    d = Diagnosis(Kind.NETWORK)

    def check() -> Done:
        box = deps.get_box()
        with deps.sessions() as db:
            credentials = [
                (PASSWORD_PURPOSE, token)
                for token in db.scalars(select(DbCredential.password_encrypted))
            ] + runtime_settings.secret_tokens(db)
        if not box.configured:
            if credentials:
                raise StepFailed(
                    f"No hay clave maestra y hay {len(credentials)} credenciales cifradas.",
                    "Define CM_SECRETS__MASTER_KEY (o CM_SECRETS__MASTER_KEY_FILE) con la clave "
                    "con la que se cifraron.",
                    code="CLAVE-maestra",
                )
            return Done(
                "Sin clave maestra.",
                warning="No se podrán guardar credenciales de fuentes de datos: define "
                "CM_SECRETS__MASTER_KEY (openssl rand -base64 32).",
            )
        unreadable, rotate = 0, 0
        for token_purpose, token in credentials:
            try:
                box.decrypt(token, token_purpose)
            except Exception:  # cualquier fallo: clave desconocida o dato dañado
                unreadable += 1
                continue
            rotate += box.needs_rotation(token)
        if unreadable:
            raise StepFailed(
                f"{unreadable} de {len(credentials)} credenciales no se pueden descifrar.",
                "Se cifraron con otra clave maestra: añádela a CM_SECRETS__PREVIOUS_KEYS.",
                code="CLAVE-desconocida",
            )
        return Done(
            f"Clave {box.current_key_id}; {len(credentials)} credenciales legibles.",
            warning=f"{rotate} cifradas con una clave anterior: ejecuta "
            "cuadro-mando-db rotate-secrets."
            if rotate
            else None,
        )

    d.run("master_key", "Clave maestra", check)
    return Section("secrets", "Cifrado de credenciales", Group.APP, d.steps)


def _redis(deps: SystemDeps) -> Section:
    d = Diagnosis(Kind.NETWORK)

    def ping() -> Done:
        started = time.perf_counter()
        deps.redis.ping()
        info = deps.redis.info()
        ms = (time.perf_counter() - started) * 1000
        policy = str(info.get("maxmemory_policy", ""))
        limited = int(info.get("maxmemory", 0) or 0) > 0
        return Done(
            f"Redis {info.get('redis_version', '?')}, {info.get('used_memory_human', '?')} en uso "
            f"({ms:.0f} ms).",
            warning=f"maxmemory-policy {policy}: Redis podría descartar trabajos en cola; usa "
            "noeviction."
            if limited and policy and policy != "noeviction"
            else None,
        )

    d.run("ping", "Conexión", ping)
    return Section("redis", "Redis", Group.APP, d.steps)


def _processes(deps: SystemDeps) -> Section:
    d = Diagnosis(Kind.NETWORK)
    queue = deps.settings.worker.queue

    def workers() -> Done:
        found = heartbeat.alive(deps.redis, "worker")
        queued = int(deps.redis.llen(f"dramatiq:{queue}"))
        pending = f" {queued} trabajos en cola." if queued else ""
        if not found:
            raise StepFailed(
                "No hay ningún worker activo." + pending,
                "Las ejecuciones, descargas y análisis se quedan en cola: arranca el servicio "
                "worker (docker compose up -d worker) y revisa sus logs.",
                code="WORKER-ninguno",
            )
        return Done(
            f"{len(found)} activo{'s' if len(found) > 1 else ''}: "
            f"{', '.join(a.instance for a in found)}.{pending}"
        )

    def scheduler() -> Done:
        found = heartbeat.alive(deps.redis, "scheduler")
        with deps.sessions() as db:
            enabled = db.scalar(
                select(func.count()).select_from(QuerySchedule).where(QuerySchedule.enabled)
            )
        if not found:
            if enabled:
                raise StepFailed(
                    f"No hay planificador activo y hay {enabled} consultas planificadas.",
                    "Arranca el servicio scheduler (docker compose up -d scheduler).",
                    code="PLANIFICADOR-ninguno",
                )
            return Done("No hay planificador activo (no hay consultas planificadas).")
        return Done(f"Activo en {found[0].instance}; {enabled or 0} consultas planificadas.")

    d.run("workers", "Workers", workers)
    # Independiente del anterior: un fallo de los workers no oculta el del planificador.
    other = Diagnosis(Kind.NETWORK)
    other.run("scheduler", "Planificador", scheduler)
    return Section("processes", "Workers y planificador", Group.APP, d.steps + other.steps)


# --- Integraciones y fuentes ---------------------------------------------------------------


def _ldap(deps: SystemDeps) -> Section:
    s = deps.settings.ldap
    if not s.enabled:
        return Section("ldap", "LDAP", Group.INTEGRATIONS, disabled="Desactivado.")
    return Section("ldap", "LDAP", Group.INTEGRATIONS, diagnose_ldap(s).diagnosis.steps)


def _llm(deps: SystemDeps) -> Section:
    s = deps.settings.llm
    if not s.enabled:
        return Section("llm", "LLM", Group.INTEGRATIONS, disabled="Desactivado.")
    return Section("llm", "LLM", Group.INTEGRATIONS, diagnose_llm(s).diagnosis.steps)


_Probe = ConnectionParams | tuple[RestSource, str] | Exception
"""Lo que se prueba de una conexión: sus parámetros, la fuente REST con su ruta, o el error."""


def _connection_checks(deps: SystemDeps) -> list[Callable[[], Section]]:
    try:
        box = deps.get_box()
        with deps.sessions() as db:
            connections = db.scalars(
                select(DbConnection).where(DbConnection.is_active).order_by(DbConnection.name)
            ).all()
            params: list[tuple[DbConnection, _Probe]] = []
            for c in connections:
                try:
                    if c.server.engine == ServerEngine.REST:
                        # Las fuentes REST se prueban como en «Probar conexión»: su ruta de prueba.
                        source = rest_source_for(
                            box,
                            c.server,
                            c.credential,
                            timeout_seconds=deps.settings.connections.test_timeout_seconds,
                        )
                        path = (c.server.rest_options or {}).get("check_path") or ""
                        params.append((c, (source, path)))
                    else:
                        params.append((c, connection_params(box, c, deps.settings.connections)))
                except Exception as exc:  # p. ej. la credencial no se puede descifrar
                    params.append((c, exc))
    except Exception:  # sin BBDD interna: ya lo dice su apartado
        return []

    def check(c: DbConnection, p: _Probe) -> Callable[[], Section]:
        def run() -> Section:
            key, title = f"connection:{c.id}", c.name
            if isinstance(p, Exception):
                step = Step(
                    "credential",
                    "Credencial",
                    StepStatus.FAILED,
                    f"No se puede descifrar la contraseña: {p}",
                    "Revisa la clave maestra (apartado «Cifrado de credenciales»).",
                )
                return Section(key, title, Group.SOURCES, [step])
            if isinstance(p, tuple):
                return Section(key, title, Group.SOURCES, probe_rest(*p).steps)
            diagnosis, _ = diagnose_connection(p, p.timeout_seconds)
            return Section(key, title, Group.SOURCES, diagnosis.steps)

        return run

    return [check(c, p) for c, p in params]


def _target_checks(deps: SystemDeps) -> list[Callable[[], Section]]:
    """Cada destino activo de los envíos, con su prueba (escribe y borra un fichero de prueba)."""
    try:
        box = deps.get_box()
        with deps.sessions() as db:
            found = db.scalars(
                select(DeliveryTarget)
                .where(DeliveryTarget.is_active == true())
                .order_by(DeliveryTarget.name)
            ).all()
            prepared: list[tuple[DeliveryTarget, targets.Secret | Exception]] = []
            for t in found:
                try:
                    secret = targets.secret_for(box, t.credential, DeliveryKind(t.kind), t.options)
                except Exception as exc:  # credencial que no se puede descifrar o que no sirve
                    prepared.append((t, exc))
                else:
                    prepared.append((t, secret))
    except Exception:  # sin BBDD interna: ya lo dice su apartado
        return []
    timeout = deps.settings.connections.test_timeout_seconds

    def check(t: DeliveryTarget, s: targets.Secret | Exception) -> Callable[[], Section]:
        def run() -> Section:
            key, title = f"target:{t.id}", t.name
            if isinstance(s, Exception):
                step = Step("credential", "Credencial", StepStatus.FAILED, str(s))
                return Section(key, title, Group.TARGETS, [step])
            diagnosis = targets.diagnose(DeliveryKind(t.kind), t.address, t.options, s, timeout)
            return Section(key, title, Group.TARGETS, diagnosis.steps)

        return run

    return [check(t, s) for t, s in prepared]


def _guard(key: str, title: str, group: Group, check: Callable[[], Section]) -> Section:
    """Un error inesperado en un apartado no debe impedir ver los demás."""
    try:
        return check()
    except Exception as exc:
        step = Step("error", "Comprobación", StepStatus.FAILED, describe(exc))
        return Section(key, title, group, [step])


SOURCES = "sources"
"""Nombre de ``only`` para las fuentes de datos (cada conexión activa)."""
TARGETS = "targets"
"""Nombre de ``only`` para los destinos de los envíos (cada destino activo)."""


def diagnose_system(deps: SystemDeps, only: set[str] | None = None) -> SystemStatus:
    """Todos los apartados, o solo los de ``only`` (claves de apartado o ``sources``)."""
    started = time.perf_counter()
    checks: list[tuple[str, str, Group, Callable[[], Section]]] = [
        ("database", "BBDD interna", Group.APP, lambda: _database(deps)),
        ("storage", "Almacenamiento de datasets", Group.APP, lambda: _storage(deps)),
        ("secrets", "Cifrado de credenciales", Group.APP, lambda: _secrets(deps)),
        ("settings", "Configuración", Group.APP, lambda: _settings(deps)),
        ("redis", "Redis", Group.APP, lambda: _redis(deps)),
        ("processes", "Workers y planificador", Group.APP, lambda: _processes(deps)),
        ("ldap", "LDAP", Group.INTEGRATIONS, lambda: _ldap(deps)),
        ("llm", "LLM", Group.INTEGRATIONS, lambda: _llm(deps)),
    ]
    checks = [c for c in checks if only is None or c[0] in only]
    sources = _connection_checks(deps) if only is None or SOURCES in only else []
    target_checks = _target_checks(deps) if only is None or TARGETS in only else []
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        futures = [pool.submit(_guard, k, t, g, c) for k, t, g, c in checks]
        futures += [
            pool.submit(_guard, f"connection:{i}", "Conexión", Group.SOURCES, c)
            for i, c in enumerate(sources)
        ]
        futures += [
            pool.submit(_guard, f"target:{i}", "Destino", Group.TARGETS, c)
            for i, c in enumerate(target_checks)
        ]
        sections = [f.result() for f in futures]
    return SystemStatus(sections, round((time.perf_counter() - started) * 1000))
