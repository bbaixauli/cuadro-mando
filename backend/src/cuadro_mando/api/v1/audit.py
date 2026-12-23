"""Consulta de la auditoría (permiso ``audit.view``)."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import func, select

from cuadro_mando.api.deps import SessionDep
from cuadro_mando.api.errors import ErrorResponse
from cuadro_mando.api.v1.schemas import Page
from cuadro_mando.audit import AuditAction, AuditObjectType, AuditResult
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.db.models import AuditEvent

router = APIRouter(
    prefix="/audit",
    tags=["auditoría"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)

AuditReader = Annotated[Principal, require(Permission.AUDIT_VIEW)]


class AuditEventOut(BaseModel):
    id: int
    occurred_at: dt.datetime
    user_id: int | None
    username: str | None
    action: str
    result: str
    object_type: str | None
    object_id: str | None
    object_name: str | None
    client_ip: str | None
    user_agent: str | None
    request_id: str | None
    duration_ms: int | None
    detail: dict[str, Any] | None

    model_config = {"from_attributes": True}


class AuditCatalog(BaseModel):
    actions: list[AuditAction]
    results: list[AuditResult]
    object_types: list[AuditObjectType]


@router.get("/catalog", response_model=AuditCatalog, summary="Acciones y resultados auditados")
def catalog(_: AuditReader) -> AuditCatalog:
    return AuditCatalog(
        actions=list(AuditAction),
        results=list(AuditResult),
        object_types=list(AuditObjectType),
    )


@router.get("/events", response_model=Page[AuditEventOut], summary="Buscar eventos de auditoría")
def list_events(  # noqa: PLR0917 (filtros de la consulta)
    db: SessionDep,
    _: AuditReader,
    username: Annotated[
        str | None, Query(max_length=100, description="Usuario (contiene, sin mayúsculas)")
    ] = None,
    action: Annotated[list[AuditAction] | None, Query()] = None,
    result: Annotated[AuditResult | None, Query()] = None,
    object_type: Annotated[AuditObjectType | None, Query()] = None,
    object_id: Annotated[str | None, Query(max_length=64)] = None,
    since: Annotated[AwareDatetime | None, Query(description="Desde (incluida)")] = None,
    until: Annotated[AwareDatetime | None, Query(description="Hasta (excluida)")] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> Page[AuditEventOut]:
    stmt = select(AuditEvent)
    if username and username.strip():
        stmt = stmt.where(func.lower(AuditEvent.username).like(f"%{username.strip().lower()}%"))
    if action:
        stmt = stmt.where(AuditEvent.action.in_([a.value for a in action]))
    if result:
        stmt = stmt.where(AuditEvent.result == result.value)
    if object_type:
        stmt = stmt.where(AuditEvent.object_type == object_type.value)
    if object_id:
        stmt = stmt.where(AuditEvent.object_id == object_id)
    if since:
        stmt = stmt.where(AuditEvent.occurred_at >= since)
    if until:
        stmt = stmt.where(AuditEvent.occurred_at < until)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    events = db.scalars(
        stmt.order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return Page(
        items=[AuditEventOut.model_validate(e) for e in events],
        total=total,
        offset=offset,
        limit=limit,
    )
