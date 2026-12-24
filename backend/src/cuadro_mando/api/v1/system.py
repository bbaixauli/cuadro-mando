"""Estado del sistema: todas las comprobaciones a la vez, para administradores."""

from __future__ import annotations

import datetime as dt
from typing import Annotated

import structlog
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from cuadro_mando.api.deps import SettingsDep
from cuadro_mando.api.v1.schemas import StepOut
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.db.types import utcnow
from cuadro_mando.diagnostics import StepStatus
from cuadro_mando.diagnostics.system import Group, SystemDeps, diagnose_system

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/system", tags=["sistema"])

SystemAdmin = Annotated[Principal, require(Permission.CONNECTIONS_MANAGE)]


class SectionOut(BaseModel):
    key: str
    title: str
    group: Group
    status: StepStatus = Field(description="El peor de sus pasos; skipped si no aplica.")
    disabled: str | None = Field(description="Motivo si no aplica (p. ej. desactivado).")
    duration_ms: int
    steps: list[StepOut]


class SystemStatusOut(BaseModel):
    ok: bool
    duration_ms: int
    checked_at: dt.datetime
    sections: list[SectionOut]


@router.get(
    "/status",
    response_model=SystemStatusOut,
    summary="Estado del sistema",
    description=(
        "Comprueba a la vez la BBDD interna (y sus migraciones), el almacenamiento de datasets, "
        "la clave maestra, Redis, workers y planificador, LDAP y LLM (si están activados) y "
        "cada conexión activa. Cada apartado es independiente y trae sus pasos con pistas. "
        "Puede tardar hasta el tiempo máximo de conexión de las integraciones."
    ),
)
def system_status(request: Request, settings: SettingsDep, _: SystemAdmin) -> SystemStatusOut:
    state = request.app.state
    result = diagnose_system(
        SystemDeps(
            settings=settings,
            engine=state.engine,
            redis=state.redis,
            storage=state.storage,
            box=state.secret_box,
            env=state.settings,
        )
    )
    failed = [s.key for s in result.sections if not s.ok]
    log.info("estado_del_sistema", ok=result.ok, fallos=failed, ms=result.duration_ms)
    return SystemStatusOut(
        ok=result.ok,
        duration_ms=result.duration_ms,
        checked_at=utcnow(),
        sections=[
            SectionOut(
                key=s.key,
                title=s.title,
                group=s.group,
                status=s.status,
                disabled=s.disabled,
                duration_ms=s.duration_ms,
                steps=[StepOut.of(step) for step in s.steps],
            )
            for s in result.sections
        ],
    )
