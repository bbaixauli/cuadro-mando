"""Página de inicio del usuario (#121): todo lo que necesita en una sola llamada."""

from __future__ import annotations

import datetime as dt
from dataclasses import asdict
from typing import Literal

import redis
import structlog
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep
from cuadro_mando.api.errors import ErrorResponse
from cuadro_mando.api.v1.favorites import FavoriteOut, FavoriteType, favorite_out
from cuadro_mando.auth.deps import CurrentPrincipal
from cuadro_mando.auth.permissions import Permission
from cuadro_mando.db.models import QuerySchedule
from cuadro_mando.favorites import VisibleObject, list_favorites
from cuadro_mando.home import (
    Welcome,
    featured_for,
    load_welcome,
    recent_objects,
    scheduled_queries,
    suggested_dashboards,
)
from cuadro_mando.jobs import heartbeat

log = structlog.get_logger(__name__)
router = APIRouter(prefix="/me", tags=["inicio"], responses={401: {"model": ErrorResponse}})


class ObjectRef(BaseModel):
    object_type: FavoriteType
    object_id: int
    name: str
    description: str | None


def _ref(obj: VisibleObject) -> ObjectRef:
    return ObjectRef(
        object_type=obj.object_type.value,
        object_id=obj.object_id,
        name=obj.name,
        description=obj.description,
    )


class RecentOut(ObjectRef):
    used_at: dt.datetime


class LastRunOut(BaseModel):
    status: str
    at: dt.datetime
    row_count: int | None
    error: str | None


class DeliveryCountsOut(BaseModel):
    success: int
    failed: int
    pending: int
    """En cola o enviándose."""
    skipped: int


class ScheduledQueryOut(BaseModel):
    query_id: int
    name: str
    enabled: bool
    next_run_at: dt.datetime | None
    last_run: LastRunOut | None
    deliveries: DeliveryCountsOut | None = Field(
        description="Entregas de la última ejecución planificada."
    )


class ScheduledOut(BaseModel):
    total: int
    failed_recently: int = Field(
        description="Consultas con alguna ejecución planificada o entrega fallida en 7 días."
    )
    items: list[ScheduledQueryOut] = Field(
        description="Las que fallan primero y luego por próxima ejecución; como mucho 10."
    )


class StatusCheckOut(BaseModel):
    key: Literal["database", "redis", "workers", "scheduler"]
    status: Literal["ok", "warning", "error"]
    detail: str | None = None


class HomeOut(BaseModel):
    welcome: Welcome | None = Field(description="Texto de bienvenida de la organización.")
    featured: list[ObjectRef] = Field(
        description="Destacados por la administración para todos o para sus roles (que puede ver)."
    )
    favorites: list[FavoriteOut]
    recent: list[RecentOut]
    suggested: list[ObjectRef] = Field(
        description="Si no hay usados recientemente: los cuadros publicados más recientes."
    )
    scheduled: ScheduledOut | None = Field(
        description="Consultas planificadas que puede editar; null si no tiene ninguna."
    )
    status: list[StatusCheckOut] | None = Field(
        description="Estado compacto del sistema; solo con el permiso `system.status`."
    )


def _status(request: Request, db: Session) -> list[StatusCheckOut]:
    """Comprobaciones ligeras: las de ``/health/ready`` y los latidos de los procesos."""
    result: list[StatusCheckOut] = []
    for key, check in request.app.state.health_checks.items():
        try:
            check()
            result.append(StatusCheckOut(key=key, status="ok"))
        except Exception as exc:  # cualquier fallo marca la dependencia como caída
            log.warning("inicio_estado_fallido", check=key, error=str(exc))
            result.append(StatusCheckOut(key=key, status="error", detail=type(exc).__name__))
    client: redis.Redis = request.app.state.redis
    try:
        workers = heartbeat.alive(client, "worker")
        schedulers = heartbeat.alive(client, "scheduler")
    except redis.RedisError:
        detail = "Sin Redis no se sabe"
        result.append(StatusCheckOut(key="workers", status="error", detail=detail))
        result.append(StatusCheckOut(key="scheduler", status="error", detail=detail))
        return result
    result.append(
        StatusCheckOut(key="workers", status="ok", detail=str(len(workers)))
        if workers
        else StatusCheckOut(key="workers", status="error", detail="0")
    )
    if schedulers:
        result.append(StatusCheckOut(key="scheduler", status="ok"))
    else:
        enabled = db.scalar(
            select(func.count()).select_from(QuerySchedule).where(QuerySchedule.enabled)
        )
        result.append(StatusCheckOut(key="scheduler", status="error" if enabled else "warning"))
    return result


@router.get(
    "/home",
    response_model=HomeOut,
    summary="Página de inicio",
    description="Bienvenida y destacados, favoritos, usados recientemente (de la auditoría del "
    "usuario, 90 días), consultas planificadas que puede editar y, con `system.status`, el "
    "estado compacto del sistema (BBDD interna, Redis, workers y planificador).",
)
def get_home(request: Request, db: SessionDep, principal: CurrentPrincipal) -> HomeOut:
    recent = recent_objects(db, principal)
    scheduled = scheduled_queries(db, principal)
    welcome = load_welcome(db)
    return HomeOut(
        welcome=None if welcome.empty else welcome,
        featured=[_ref(o) for o in featured_for(db, principal)],
        favorites=[favorite_out(f) for f in list_favorites(db, principal)],
        recent=[RecentOut(**_ref(r.object).model_dump(), used_at=r.used_at) for r in recent],
        suggested=[] if recent else [_ref(o) for o in suggested_dashboards(db, principal)],
        scheduled=ScheduledOut(
            total=scheduled.total,
            failed_recently=scheduled.failed_recently,
            items=[
                ScheduledQueryOut(
                    query_id=q.query_id,
                    name=q.name,
                    enabled=q.enabled,
                    next_run_at=q.next_run_at,
                    last_run=LastRunOut(**asdict(q.last_run)) if q.last_run else None,
                    deliveries=DeliveryCountsOut(**asdict(q.deliveries)) if q.deliveries else None,
                )
                for q in scheduled.items
            ],
        )
        if scheduled
        else None,
        status=_status(request, db) if principal.has(Permission.SYSTEM_STATUS) else None,
    )
