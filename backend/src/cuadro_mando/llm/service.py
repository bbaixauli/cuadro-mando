"""Peticiones al LLM en nombre de un usuario, con auditoría (modelo, tokens, duración).

El contenido de las peticiones y respuestas no se guarda en la auditoría: puede llevar datos.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends

from cuadro_mando.api.deps import SettingsDep
from cuadro_mando.audit import AuditAction, AuditObjectType, Auditor, AuditResult
from cuadro_mando.db.models import User
from cuadro_mando.llm.client import LlmClient, LlmError, LlmReply, LlmUseCase, Message


def get_llm_client(settings: SettingsDep) -> LlmClient:
    return LlmClient(settings.llm)


LlmClientDep = Annotated[LlmClient, Depends(get_llm_client)]


def ask(
    client: LlmClient,
    audit: Auditor,
    user: User | None,
    messages: list[Message],
    *,
    use_case: LlmUseCase,
    json_mode: bool = False,
    max_tokens: int | None = None,
    object_type: AuditObjectType | None = None,
    object_id: int | str | None = None,
    object_name: str | None = None,
    detail: dict[str, Any] | None = None,
) -> LlmReply:
    """Pide una respuesta al LLM y la audita; si falla, el evento se guarda igualmente."""
    event: dict[str, Any] = {
        "object_type": object_type,
        "object_id": object_id,
        "object_name": object_name,
    }
    base = {"use_case": str(use_case), **(detail or {})}
    try:
        reply = client.chat(
            messages,
            use_case=use_case,
            user=user.username if user else None,
            json_mode=json_mode,
            max_tokens=max_tokens,
        )
    except LlmError as exc:
        audit(
            AuditAction.LLM_REQUEST,
            user,
            result=AuditResult.FAILURE,
            detail={**base, "model": client.model_for(use_case), "error": exc.message},
            **event,
        )
        audit.db.commit()  # el evento se guarda aunque la petición falle
        raise
    audit(
        AuditAction.LLM_REQUEST,
        user,
        detail={**base, **reply.usage(), "truncated": reply.truncated},
        **event,
    )
    return reply
