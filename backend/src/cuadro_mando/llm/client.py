"""Cliente del proxy LiteLLM (API de *chat completions* compatible con OpenAI).

El cliente no sabe nada de usuarios ni de auditoría: eso lo pone :mod:`cuadro_mando.llm.service`.
Cada caso de uso puede tener su propio modelo; si no, se usa el modelo por defecto.
"""

from __future__ import annotations

import ssl
import time
from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus
from typing import Any

import httpx2
import structlog

from cuadro_mando.api.errors import AppError
from cuadro_mando.config import LlmSettings

log = structlog.get_logger(__name__)

_ERROR_TEXT_MAX = 300


class LlmUseCase(StrEnum):
    SQL = "sql"
    DASHBOARD = "dashboard"
    ANALYSIS = "analysis"
    TEST = "test"


class LlmError(AppError):
    """El LLM no está disponible o no ha respondido como se esperaba."""

    status_code = HTTPStatus.BAD_GATEWAY
    code = "llm_error"


class LlmDisabledError(LlmError):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "llm_disabled"


class LlmTimeoutError(LlmError):
    status_code = HTTPStatus.GATEWAY_TIMEOUT
    code = "llm_timeout"


@dataclass(frozen=True, slots=True)
class Message:
    role: str  # system, user o assistant
    content: str


@dataclass(frozen=True, slots=True)
class LlmReply:
    content: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    duration_ms: int
    finish_reason: str | None = None

    @property
    def truncated(self) -> bool:
        """La respuesta se cortó por el límite de tokens."""
        return self.finish_reason == "length"

    def usage(self) -> dict[str, Any]:
        """Datos para la auditoría (nunca el contenido)."""
        return {
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "llm_ms": self.duration_ms,
        }


def ssl_context(settings: LlmSettings) -> ssl.SSLContext | bool:
    """Contexto TLS: las CA del sistema más la CA propia del proxy, si la hay."""
    if not settings.tls_verify:
        return False
    context = ssl.create_default_context()
    if settings.ca_file:
        context.load_verify_locations(cafile=str(settings.ca_file))
    if settings.ca_pem:
        context.load_verify_locations(cadata=settings.ca_pem)
    return context


class LlmClient:
    def __init__(
        self, settings: LlmSettings, *, transport: httpx2.BaseTransport | None = None
    ) -> None:
        self.settings = settings
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return self.settings.enabled and bool(self.settings.base_url)

    def model_for(self, use_case: LlmUseCase) -> str | None:
        specific = {
            LlmUseCase.SQL: self.settings.model_sql,
            LlmUseCase.DASHBOARD: self.settings.model_dashboard,
            LlmUseCase.ANALYSIS: self.settings.model_analysis,
        }.get(use_case)
        return specific or self.settings.model

    def available(self, use_case: LlmUseCase) -> bool:
        return self.enabled and self.model_for(use_case) is not None

    def _client(self) -> httpx2.Client:
        headers = {"Accept": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key.get_secret_value()}"
        return httpx2.Client(
            base_url=(self.settings.base_url or "").rstrip("/"),
            headers=headers,
            timeout=httpx2.Timeout(self.settings.timeout_seconds, connect=15),
            verify=ssl_context(self.settings),
            proxy=self.settings.proxy,
            trust_env=self.settings.proxy is None,  # sin proxy propio, HTTPS_PROXY / NO_PROXY
            transport=self._transport,
        )

    def chat(
        self,
        messages: list[Message],
        *,
        use_case: LlmUseCase,
        user: str | None = None,
        json_mode: bool = False,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> LlmReply:
        """Una petición de *chat completion*; lanza :class:`LlmError` si algo falla."""
        if not self.enabled:
            raise LlmDisabledError("Las funciones con LLM no están activadas.")
        model = self.model_for(use_case)
        if model is None:
            raise LlmDisabledError(f"No hay un modelo configurado para «{use_case}».")
        body: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": max_tokens or self.settings.max_tokens,
            "temperature": (self.settings.temperature if temperature is None else temperature),
        }
        if user:
            body["user"] = user  # LiteLLM lo usa para el gasto por usuario
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        started = time.perf_counter()
        try:
            with self._client() as client:
                response = client.post(
                    "/v1/chat/completions",
                    json=body,
                    headers={"X-Cuadro-Mando-Use-Case": str(use_case)},
                )
        except httpx2.TimeoutException as exc:
            raise LlmTimeoutError("El LLM no ha respondido a tiempo.") from exc
        except httpx2.HTTPError as exc:
            log.warning("llm_no_disponible", error=str(exc))
            raise LlmError(f"No se puede contactar con el LLM: {exc}") from exc
        duration_ms = round((time.perf_counter() - started) * 1000)
        if response.status_code >= HTTPStatus.BAD_REQUEST:
            raise LlmError(
                f"El LLM ha rechazado la petición ({response.status_code}).",
                detail={"status": response.status_code, "error": _error_text(response)},
            )
        return _reply(response, model, duration_ms)

    def _get(self, path: str) -> httpx2.Response:
        try:
            with self._client() as client:
                response = client.get(path)
        except httpx2.TimeoutException as exc:
            raise LlmTimeoutError("El LLM no ha respondido a tiempo.") from exc
        except httpx2.HTTPError as exc:
            raise LlmError(f"No se puede contactar con el LLM: {exc}") from exc
        if response.status_code >= HTTPStatus.BAD_REQUEST:
            raise LlmError(
                f"El LLM ha rechazado la petición ({response.status_code}).",
                detail={"status": response.status_code, "error": _error_text(response)},
            )
        return response

    def models(self) -> list[str]:
        """Modelos que la clave puede usar (``GET /v1/models``); lanza :class:`LlmError`."""
        response = self._get("/v1/models")
        try:
            data = response.json()["data"]
            return [str(item["id"]) for item in data]
        except (ValueError, KeyError, TypeError) as exc:
            raise LlmError(
                "La respuesta no tiene el formato de la API de OpenAI.",
                detail={
                    "status": response.status_code,
                    "content_type": response.headers.get("content-type", ""),
                    "error": response.text[:_ERROR_TEXT_MAX],
                },
            ) from exc

    def _optional(self, path: str) -> Any:
        """JSON de un endpoint propio de LiteLLM; ``None`` si no lo hay o no responde."""
        try:
            return self._get(path).json()
        except (LlmError, ValueError):
            return None

    def model_info(self) -> dict[str, ModelInfo] | None:
        """Límites de cada modelo (``GET /model/info`` de LiteLLM); ``None`` si no lo hay."""
        payload = self._optional("/model/info")
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            return None
        found: dict[str, ModelInfo] = {}
        for item in data:
            if not isinstance(item, dict) or not item.get("model_name"):
                continue
            raw = item.get("model_info")
            info: dict[str, Any] = raw if isinstance(raw, dict) else {}
            name = str(item["model_name"])
            output = _int(info.get("max_output_tokens")) or _int(info.get("max_tokens"))
            found.setdefault(
                name,
                ModelInfo(
                    name,
                    max_input_tokens=_int(info.get("max_input_tokens")),
                    max_output_tokens=output,
                ),
            )
        return found or None

    def key_info(self) -> KeyInfo | None:
        """Datos de la clave virtual (``GET /key/info`` de LiteLLM); ``None`` si no lo hay."""
        payload = self._optional("/key/info")
        info = payload.get("info") if isinstance(payload, dict) else None
        if not isinstance(info, dict):
            return None
        models = info.get("models")
        return KeyInfo(
            models=[str(m) for m in models] if isinstance(models, list) else [],
            spend=_number(info.get("spend")),
            max_budget=_number(info.get("max_budget")),
            expires=str(info["expires"]) if info.get("expires") else None,
            blocked=bool(info.get("blocked")),
        )


@dataclass(frozen=True, slots=True)
class ModelInfo:
    name: str
    max_input_tokens: int | None = None
    max_output_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class KeyInfo:
    models: list[str]
    """Modelos permitidos (vacía: todos)."""
    spend: float | None
    max_budget: float | None
    expires: str | None
    blocked: bool


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _error_text(response: httpx2.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:_ERROR_TEXT_MAX]
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        return str(error.get("message", ""))[:_ERROR_TEXT_MAX]
    return str(error or payload)[:_ERROR_TEXT_MAX]


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _reply(response: httpx2.Response, model: str, duration_ms: int) -> LlmReply:
    try:
        payload = response.json()
        choice = payload["choices"][0]
        content = choice["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LlmError("La respuesta del LLM no tiene el formato esperado.") from exc
    if not isinstance(content, str):
        raise LlmError("La respuesta del LLM no tiene texto.")
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    return LlmReply(
        content=content,
        model=str(payload.get("model") or model),
        prompt_tokens=_int(usage.get("prompt_tokens")),
        completion_tokens=_int(usage.get("completion_tokens")),
        total_tokens=_int(usage.get("total_tokens")),
        duration_ms=duration_ms,
        finish_reason=choice.get("finish_reason"),
    )
