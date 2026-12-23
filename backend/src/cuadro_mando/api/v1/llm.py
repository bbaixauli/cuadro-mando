"""Estado de las funciones con LLM y prueba de la conexión con LiteLLM."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from cuadro_mando.api.deps import SettingsDep
from cuadro_mando.api.errors import ErrorResponse
from cuadro_mando.audit import AuditDep
from cuadro_mando.auth.deps import get_principal, require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.config import LlmDataPolicy
from cuadro_mando.llm.client import LlmUseCase, Message
from cuadro_mando.llm.service import LlmClientDep, ask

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
    model: str
    reply: str
    duration_ms: int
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
    summary="Probar la conexión con el LLM",
    description="Envía una petición mínima al modelo por defecto. Queda auditada.",
    responses={
        502: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
)
def test(client: LlmClientDep, audit: AuditDep, principal: LlmAdmin) -> LlmTestResult:
    reply = ask(
        client,
        audit,
        principal.user,
        [
            Message("system", "Responde solo con la palabra OK."),
            Message("user", "Prueba de conexión."),
        ],
        use_case=LlmUseCase.TEST,
        max_tokens=10,
    )
    return LlmTestResult(
        model=reply.model,
        reply=reply.content[:200],
        duration_ms=reply.duration_ms,
        prompt_tokens=reply.prompt_tokens,
        completion_tokens=reply.completion_tokens,
        total_tokens=reply.total_tokens,
    )
