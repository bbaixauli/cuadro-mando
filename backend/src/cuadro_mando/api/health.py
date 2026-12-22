"""Healthchecks para orquestadores (Docker, Kubernetes).

- ``/health/live``: el proceso responde.
- ``/health/ready``: las dependencias (BBDD interna, Redis…) están disponibles.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from http import HTTPStatus
from typing import Literal

import structlog
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

HealthCheck = Callable[[], None]
"""Función que no devuelve nada si la dependencia está disponible o lanza una excepción."""

log = structlog.get_logger(__name__)
router = APIRouter(prefix="/health", tags=["salud"])


class CheckResult(BaseModel):
    status: Literal["ok", "error"]
    duration_ms: float
    error: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "error"]
    checks: dict[str, CheckResult] = {}


@router.get("/live", response_model=HealthResponse)
def live() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get(
    "/ready",
    response_model=HealthResponse,
    responses={HTTPStatus.SERVICE_UNAVAILABLE.value: {"model": HealthResponse}},
)
def ready(request: Request, response: Response) -> HealthResponse:
    checks: dict[str, HealthCheck] = request.app.state.health_checks
    results: dict[str, CheckResult] = {}
    for name, check in checks.items():
        start = time.perf_counter()
        try:
            check()
            results[name] = CheckResult(status="ok", duration_ms=_ms(start))
        except Exception as exc:  # cualquier fallo marca la dependencia como caída
            log.warning("healthcheck_fallido", check=name, error=str(exc))
            results[name] = CheckResult(
                status="error", duration_ms=_ms(start), error=type(exc).__name__
            )
    healthy = all(r.status == "ok" for r in results.values())
    if not healthy:
        response.status_code = HTTPStatus.SERVICE_UNAVAILABLE
    return HealthResponse(status="ok" if healthy else "error", checks=results)


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)
