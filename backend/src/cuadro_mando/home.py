"""Página de inicio (#121): usados recientemente, consultas planificadas, bienvenida y destacados.

- **Usados recientemente**: los últimos objetos distintos que ha usado el usuario, desde su
  auditoría (sin tablas ni contadores propios). Las descargas de un dataset se atribuyen a su
  consulta, su tabla o el dato combinado.
- **Planificadas**: las consultas planificadas que el usuario puede editar, con su última ejecución
  planificada, la próxima y sus envíos.
- **Bienvenida y destacados**: los configura quien tiene ``appearance.manage``. La bienvenida se
  guarda aparte de la apariencia, que es pública (la lee la pantalla de acceso). Destacar no da
  permisos: cada uno solo ve los destacados que puede ver.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import delete, desc, func, or_, select
from sqlalchemy.orm import Session

from cuadro_mando.appearance import url as appearance_url
from cuadro_mando.audit import AuditAction, AuditResult
from cuadro_mando.auth.authz import accessible_object_ids
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Principal
from cuadro_mando.db.models import (
    AppConfig,
    AuditEvent,
    Dashboard,
    Dataset,
    DatasetKind,
    DatasetSnapshot,
    DeliveryRun,
    DeliveryStatus,
    HomeFeatured,
    ObjectGrant,
    QueryDelivery,
    QuerySchedule,
    SavedQuery,
    SnapshotStatus,
)
from cuadro_mando.favorites import FAVORITE_TYPES, VisibleObject, visible_objects
from cuadro_mando.jobs.scheduler import next_run

RECENT_LIMIT = 8
RECENT_DAYS = 90
"""Solo se mira la auditoría de estos días, para que la consulta sea rápida."""
_RECENT_SCAN = 200
"""Objetos distintos que se leen de la auditoría antes de filtrar los que aún se pueden ver."""
RECENT_ACTIONS = (
    AuditAction.DASHBOARD_VIEW,
    AuditAction.QUERY_RUN,
    AuditAction.QUERY_PREVIEW,
    AuditAction.DATASET_DOWNLOAD,
)
SUGGESTED_LIMIT = 6
SCHEDULED_LIMIT = 10
FAILED_DAYS = 7
SCHEDULE_TRIGGER = "schedule"


@dataclass(frozen=True, slots=True)
class Recent:
    object: VisibleObject
    used_at: dt.datetime


def _object_key(object_type: str, object_id: str) -> tuple[ObjectType, int] | None:
    try:
        return ObjectType(object_type), int(object_id)
    except ValueError:
        return None


def _dataset_owners(db: Session, ids: Iterable[int]) -> dict[int, tuple[ObjectType, int]]:
    """A qué objeto se atribuye el uso de cada dataset: su consulta, su tabla o él mismo si es
    combinado. Los del sistema (auditoría) no cuentan."""
    wanted = sorted(set(ids))
    if not wanted:
        return {}
    result: dict[int, tuple[ObjectType, int]] = {}
    rows = db.execute(
        select(Dataset.id, Dataset.kind, Dataset.query_id, Dataset.table_id).where(
            Dataset.id.in_(wanted)
        )
    )
    for row in rows:
        if row.query_id is not None:
            result[row.id] = (ObjectType.QUERY, row.query_id)
        elif row.table_id is not None:
            result[row.id] = (ObjectType.TABLE, row.table_id)
        elif row.kind == DatasetKind.COMBINED:
            result[row.id] = (ObjectType.DATASET, row.id)
    return result


def recent_objects(
    db: Session, principal: Principal, *, now: dt.datetime | None = None
) -> list[Recent]:
    """Los últimos ``RECENT_LIMIT`` objetos distintos que el usuario ha usado y aún puede ver."""
    since = (now or dt.datetime.now(dt.UTC)) - dt.timedelta(days=RECENT_DAYS)
    used_at = func.max(AuditEvent.occurred_at).label("used_at")
    rows = db.execute(
        select(AuditEvent.object_type, AuditEvent.object_id, used_at)
        .where(
            AuditEvent.user_id == principal.user.id,
            AuditEvent.occurred_at >= since,
            AuditEvent.action.in_([str(a) for a in RECENT_ACTIONS]),
            AuditEvent.result == AuditResult.SUCCESS,
            AuditEvent.object_id.is_not(None),
        )
        .group_by(AuditEvent.object_type, AuditEvent.object_id)
        .order_by(desc(used_at))
        .limit(_RECENT_SCAN)
    ).all()
    keys = [(k, r.used_at) for r in rows if (k := _object_key(r.object_type, r.object_id))]
    owners = _dataset_owners(db, [i for (t, i), _ in keys if t == ObjectType.DATASET])
    last: dict[tuple[ObjectType, int], dt.datetime] = {}
    for (object_type, object_id), at in keys:
        key = (
            owners.get(object_id) if object_type == ObjectType.DATASET else (object_type, object_id)
        )
        if key is not None and (key not in last or at > last[key]):
            last[key] = at
    found: list[Recent] = []
    for object_type in FAVORITE_TYPES:
        ids = [i for t, i in last if t == object_type]
        found.extend(
            Recent(obj, last[object_type, obj.object_id])
            for obj in visible_objects(db, principal, object_type, ids).values()
        )
    found.sort(key=lambda r: r.used_at, reverse=True)
    return found[:RECENT_LIMIT]


def suggested_dashboards(db: Session, principal: Principal) -> list[VisibleObject]:
    """Para quien aún no ha usado nada: los cuadros publicados más recientes que puede ver."""
    ids = list(
        db.scalars(
            select(Dashboard.id)
            .where(Dashboard.published_at.is_not(None), Dashboard.system_key.is_(None))
            .order_by(desc(Dashboard.published_at))
            .limit(_RECENT_SCAN)
        )
    )
    objects = visible_objects(db, principal, ObjectType.DASHBOARD, ids)
    return [objects[i] for i in ids if i in objects][:SUGGESTED_LIMIT]


# --- Consultas planificadas ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LastRun:
    status: str
    at: dt.datetime
    row_count: int | None
    error: str | None


@dataclass(frozen=True, slots=True)
class DeliveryCounts:
    success: int = 0
    failed: int = 0
    pending: int = 0
    skipped: int = 0


@dataclass(frozen=True, slots=True)
class ScheduledQuery:
    query_id: int
    name: str
    enabled: bool
    next_run_at: dt.datetime | None
    last_run: LastRun | None
    deliveries: DeliveryCounts | None
    """Entregas de la última ejecución planificada; ``None`` si no hubo."""

    @property
    def failing(self) -> bool:
        return (self.last_run is not None and self.last_run.status == SnapshotStatus.FAILED) or (
            self.deliveries is not None and self.deliveries.failed > 0
        )


@dataclass(frozen=True, slots=True)
class ScheduledSummary:
    total: int
    failed_recently: int
    """Consultas con alguna ejecución planificada o entrega fallida en ``FAILED_DAYS`` días."""
    items: list[ScheduledQuery]
    """Las que fallan primero y luego por próxima ejecución; como mucho ``SCHEDULED_LIMIT``."""


def _last_scheduled_runs(db: Session, dataset_ids: list[int]) -> dict[int, DatasetSnapshot]:
    latest = (
        select(func.max(DatasetSnapshot.id))
        .where(
            DatasetSnapshot.dataset_id.in_(dataset_ids),
            DatasetSnapshot.trigger_type == SCHEDULE_TRIGGER,
        )
        .group_by(DatasetSnapshot.dataset_id)
    )
    snapshots = db.scalars(select(DatasetSnapshot).where(DatasetSnapshot.id.in_(latest)))
    return {s.dataset_id: s for s in snapshots}


_DELIVERY_BUCKETS: dict[str, str] = {
    DeliveryStatus.SUCCESS: "success",
    DeliveryStatus.FAILED: "failed",
    DeliveryStatus.SKIPPED: "skipped",
}


def _delivery_counts(db: Session, snapshot_ids: list[int]) -> dict[int, DeliveryCounts]:
    if not snapshot_ids:
        return {}
    counts: dict[int, dict[str, int]] = {}
    rows = db.execute(
        select(DeliveryRun.snapshot_id, DeliveryRun.status, func.count())
        .where(DeliveryRun.snapshot_id.in_(snapshot_ids))
        .group_by(DeliveryRun.snapshot_id, DeliveryRun.status)
    )
    for snapshot_id, status, n in rows:
        bucket = counts.setdefault(snapshot_id, {})
        key = _DELIVERY_BUCKETS.get(str(status), "pending")
        bucket[key] = bucket.get(key, 0) + n
    return {k: DeliveryCounts(**v) for k, v in counts.items()}


def _failed_recently(
    db: Session, query_ids: list[int], dataset_ids: list[int], since: dt.datetime
) -> int:
    failed = set(
        db.scalars(
            select(Dataset.query_id)
            .join(DatasetSnapshot, DatasetSnapshot.dataset_id == Dataset.id)
            .where(
                Dataset.id.in_(dataset_ids),
                DatasetSnapshot.trigger_type == SCHEDULE_TRIGGER,
                DatasetSnapshot.status == SnapshotStatus.FAILED,
                DatasetSnapshot.started_at >= since,
            )
            .distinct()
        )
    )
    failed.update(
        db.scalars(
            select(QueryDelivery.query_id)
            .join(DeliveryRun, DeliveryRun.delivery_id == QueryDelivery.id)
            .where(
                QueryDelivery.query_id.in_(query_ids),
                DeliveryRun.status == DeliveryStatus.FAILED,
                DeliveryRun.created_at >= since,
            )
            .distinct()
        )
    )
    return len(failed)


def scheduled_queries(
    db: Session, principal: Principal, *, now: dt.datetime | None = None
) -> ScheduledSummary | None:
    """Consultas planificadas que el usuario puede editar; ``None`` si no tiene ninguna."""
    now = now or dt.datetime.now(dt.UTC)
    editable = accessible_object_ids(db, principal, ObjectType.QUERY, ObjectPermission.EDIT)
    if editable is not None and not editable:
        return None
    stmt = select(QuerySchedule, SavedQuery.name).join(
        SavedQuery, SavedQuery.id == QuerySchedule.query_id
    )
    if editable is not None:
        stmt = stmt.where(SavedQuery.id.in_(sorted(editable)))
    rows = db.execute(stmt).all()
    if not rows:
        return None
    query_ids = [schedule.query_id for schedule, _ in rows]
    datasets: dict[int, int] = {
        row.query_id: row.id
        for row in db.execute(
            select(Dataset.query_id, Dataset.id).where(Dataset.query_id.in_(query_ids))
        )
    }
    dataset_ids = list(datasets.values())
    runs = _last_scheduled_runs(db, dataset_ids) if dataset_ids else {}
    deliveries = _delivery_counts(db, [s.id for s in runs.values()])
    items: list[ScheduledQuery] = []
    for schedule, name in rows:
        run = runs.get(datasets.get(schedule.query_id, -1))
        items.append(
            ScheduledQuery(
                query_id=schedule.query_id,
                name=name,
                enabled=schedule.enabled,
                next_run_at=next_run(schedule.cron, schedule.timezone, now)
                if schedule.enabled
                else None,
                last_run=LastRun(
                    status=run.status,
                    at=run.finished_at or run.started_at,
                    row_count=run.row_count,
                    error=run.error,
                )
                if run
                else None,
                deliveries=deliveries.get(run.id) if run else None,
            )
        )
    far = dt.datetime.max.replace(tzinfo=dt.UTC)
    items.sort(key=lambda q: (not q.failing, q.next_run_at or far, q.name.lower()))
    since = now - dt.timedelta(days=FAILED_DAYS)
    return ScheduledSummary(
        total=len(items),
        failed_recently=_failed_recently(db, query_ids, dataset_ids, since) if dataset_ids else 0,
        items=items[:SCHEDULED_LIMIT],
    )


# --- Bienvenida y destacados (los configura la administración) ------------------------------

WELCOME_CONFIG = "home.welcome"
MAX_FEATURED = 20


class HomeLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Annotated[str, StringConstraints(min_length=1, max_length=80, strip_whitespace=True)]
    url: str = Field(description="http(s)://, mailto: o una ruta que empiece por /.")

    @field_validator("url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        checked = appearance_url(value)
        if checked is None:
            raise ValueError("Falta la dirección del enlace")
        return checked


class Welcome(BaseModel):
    """Texto de bienvenida de la página de inicio, con sus enlaces. Sin HTML: los saltos de línea
    separan párrafos."""

    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, StringConstraints(max_length=2000, strip_whitespace=True)] | None = None
    links: list[HomeLink] = Field(default=[], max_length=6)

    @field_validator("text")
    @classmethod
    def _empty_is_none(cls, value: str | None) -> str | None:
        return value or None

    @property
    def empty(self) -> bool:
        return self.text is None and not self.links


def load_welcome(db: Session) -> Welcome:
    row = db.get(AppConfig, WELCOME_CONFIG)
    return Welcome.model_validate(row.value) if row else Welcome()


def save_welcome(db: Session, welcome: Welcome) -> None:
    value = welcome.model_dump(mode="json")
    row = db.get(AppConfig, WELCOME_CONFIG)
    if welcome.empty:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(AppConfig(name=WELCOME_CONFIG, value=value, description="Bienvenida del inicio"))
    else:
        row.value = value


@dataclass(frozen=True, slots=True)
class Featured:
    object_type: ObjectType
    object_id: int
    role_ids: list[int]
    """Vacía: para todos."""


def load_featured(db: Session) -> list[Featured]:
    """Destacados en su orden, con sus roles."""
    rows = db.scalars(select(HomeFeatured).order_by(HomeFeatured.position, HomeFeatured.id))
    items: dict[int, Featured] = {}
    for row in rows:
        item = items.setdefault(
            row.position, Featured(ObjectType(row.object_type), row.object_id, [])
        )
        if row.role_id is not None:
            item.role_ids.append(row.role_id)
    return list(items.values())


def save_featured(db: Session, items: list[Featured]) -> None:
    db.execute(delete(HomeFeatured))
    for position, item in enumerate(items):
        role_ids: list[int | None] = [*sorted(set(item.role_ids))] or [None]
        for role_id in role_ids:
            db.add(
                HomeFeatured(
                    object_type=item.object_type,
                    object_id=item.object_id,
                    role_id=role_id,
                    position=position,
                )
            )
    db.flush()


def roles_without_access(db: Session, item: Featured) -> list[int]:
    """Roles del destacado que no pueden ver el objeto (no tienen ningún permiso sobre él)."""
    if not item.role_ids:
        return []
    granted = set(
        db.scalars(
            select(ObjectGrant.role_id).where(
                ObjectGrant.object_type == item.object_type,
                ObjectGrant.object_id == item.object_id,
                ObjectGrant.role_id.in_(item.role_ids),
            )
        )
    )
    return [r for r in item.role_ids if r not in granted]


def featured_for(db: Session, principal: Principal) -> list[VisibleObject]:
    """Destacados para el usuario (para todos o para alguno de sus roles) que puede ver."""
    roles = or_(
        HomeFeatured.role_id.is_(None),
        HomeFeatured.role_id.in_(sorted(principal.role_ids or {-1})),
    )
    rows = db.execute(
        select(HomeFeatured.object_type, HomeFeatured.object_id, HomeFeatured.position)
        .where(roles)
        .order_by(HomeFeatured.position)
    ).all()
    order: dict[tuple[ObjectType, int], int] = {}
    for row in rows:
        order.setdefault((ObjectType(row.object_type), row.object_id), row.position)
    found: list[tuple[int, VisibleObject]] = []
    for object_type in FAVORITE_TYPES:
        ids = [i for t, i in order if t == object_type]
        found.extend(
            (order[object_type, obj.object_id], obj)
            for obj in visible_objects(db, principal, object_type, ids).values()
        )
    return [obj for _, obj in sorted(found, key=lambda pair: pair[0])]
