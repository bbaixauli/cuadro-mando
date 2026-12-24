"""Estado de las funciones con LLM y prueba de la conexión con LiteLLM."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from cuadro_mando.api.deps import SettingsDep
from cuadro_mando.api.v1.schemas import StepOut
from cuadro_mando.audit import AuditAction, AuditDep, AuditResult
from cuadro_mando.auth.deps import get_principal, require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.config import LlmDataPolicy, LlmSettings
from cuadro_mando.diagnostics.llm import diagnose_llm
from cuadro_mando.llm.client import LlmUseCase
from cuadro_mando.llm.service import LlmClientDep

router = APIRouter(prefix="/llm", tags=["llm"])

LlmAdmin = Annotated[Principal, require(Permission.CONNECTIONS_MANAGE)]


class LlmUseCases(BaseModel):
    sql: bool
    dashboard: bool
    analysis: bool


class LlmDataLimits(BaseModel):
    """Qué datos se envían al LLM según la política configurada."""

    policy: LlmDataPolicy
    datasets_allowed_by_default: bool
    sample_rows: int
    component_rows: int
    example_values: int


class LlmStatus(BaseModel):
    enabled: bool
    use_cases: LlmUseCases
    data: LlmDataLimits


class LlmTestResult(BaseModel):
    ok: bool
    duration_ms: int
    steps: list[StepOut]
    model: str | None = Field(description="Modelo que ha respondido (el de por defecto).")
    reply: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None


@router.get(
    "/status",
    response_model=LlmStatus,
    summary="Funciones con LLM disponibles",
    description=(
        "Si están activadas, qué casos de uso tienen un modelo configurado y qué datos se "
        "envían según la política de datos."
    ),
    dependencies=[Depends(get_principal)],
)
def status(client: LlmClientDep, settings: SettingsDep) -> LlmStatus:
    limits = settings.llm.limits()
    return LlmStatus(
        data=LlmDataLimits(
            policy=limits.policy,
            datasets_allowed_by_default=limits.datasets_allowed_by_default,
            sample_rows=limits.sample_rows,
            component_rows=limits.component_rows,
            example_values=limits.example_values,
        ),
        enabled=client.enabled,
        use_cases=LlmUseCases(
            sql=client.available(LlmUseCase.SQL),
            dashboard=client.available(LlmUseCase.DASHBOARD),
            analysis=client.available(LlmUseCase.ANALYSIS),
        ),
    )


@router.post(
    "/test",
    response_model=LlmTestResult,
    summary="Probar el LLM",
    description=(
        "Revisa por pasos la configuración (``CM_LLM__*``), la ruta (directa o por proxy), DNS, "
        "TCP, TLS, la API (``GET /v1/models`` con la clave), que los modelos configurados "
        "existan, la clave y los límites de los modelos (con LiteLLM) y una respuesta mínima "
        "de cada uno. Cada paso trae, si falla, una pista de qué "
        "revisar. Se prueba aunque las funciones con LLM estén desactivadas. Queda auditado "
        "como petición al LLM (sin el contenido)."
    ),
)
def test(settings: SettingsDep, audit: AuditDep, principal: LlmAdmin) -> LlmTestResult:
    return run_llm_test(settings.llm, audit, principal)


def run_llm_test(
    settings: LlmSettings, audit: AuditDep, principal: Principal, **extra: Any
) -> LlmTestResult:
    """Diagnóstico con ``settings`` (la configuración vigente o un borrador sin guardar)."""
    result = diagnose_llm(settings, user=principal.username)
    diagnosis, reply = result.diagnosis, result.reply
    failed = diagnosis.failure
    base: dict[str, Any] = {"use_case": str(LlmUseCase.TEST), **extra}
    if failed is not None:
        audit(
            AuditAction.LLM_REQUEST,
            principal.user,
            result=AuditResult.FAILURE,
            detail={
                **base,
                "model": settings.model,
                "step": failed.key,
                "error": failed.message,
            },
        )
    elif reply is not None:
        audit(AuditAction.LLM_REQUEST, principal.user, detail={**base, **reply.usage()})
    return LlmTestResult(
        ok=diagnosis.ok,
        duration_ms=diagnosis.duration_ms,
        steps=[StepOut.of(step) for step in diagnosis.steps],
        model=reply.model if reply else None,
        reply=reply.content[:200] if reply else None,
        prompt_tokens=reply.prompt_tokens if reply else None,
        completion_tokens=reply.completion_tokens if reply else None,
        total_tokens=reply.total_tokens if reply else None,
    )
