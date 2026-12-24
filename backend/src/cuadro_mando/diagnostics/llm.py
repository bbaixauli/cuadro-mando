"""Diagnóstico por pasos del LLM (proxy LiteLLM o cualquier API compatible con OpenAI).

1. Configuración: URL, modelos, CA, ``/v1`` de más en la URL…
2. Ruta: directa o por proxy (``CM_LLM__PROXY`` o ``HTTPS_PROXY`` / ``NO_PROXY``).
3. DNS y TCP del LLM (o del proxy, si se pasa por él) y TLS si la conexión es directa.
4. API: ``GET /v1/models`` con la clave, que distingue clave no válida, URL equivocada o una
   página que no es la API (la interfaz web, una página del proxy…).
5. Modelos: que cada modelo configurado esté entre los que la clave puede usar; con LiteLLM,
   además, la clave (bloqueo, caducidad, presupuesto) y los límites de cada modelo frente a
   ``max_tokens`` y el contexto del análisis.
6. Respuesta: una petición mínima a cada modelo configurado.
"""

from __future__ import annotations

import functools
import ssl
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any
from urllib.parse import urlsplit

import httpx2

from cuadro_mando.config import LlmSettings, tls_context
from cuadro_mando.diagnostics import Diagnosis, Done, StepFailed
from cuadro_mando.diagnostics.catalog import Kind, explain
from cuadro_mando.diagnostics.network import connect_tcp, resolve, tcp, tls
from cuadro_mando.llm.client import (
    KeyInfo,
    LlmClient,
    LlmError,
    LlmReply,
    LlmTimeoutError,
    LlmUseCase,
    Message,
    ModelInfo,
)

_PROBE = [
    Message("system", "Responde solo con la palabra OK."),
    Message("user", "Prueba de conexión."),
]
_MODELS_SHOWN = 15


@dataclass(frozen=True, slots=True)
class _Route:
    host: str
    port: int
    secure: bool
    proxy: str | None
    proxy_source: str | None
    """``CM_LLM__PROXY`` o la variable de entorno de la que sale el proxy."""


@dataclass(slots=True)
class LlmDiagnosis:
    diagnosis: Diagnosis
    reply: LlmReply | None = None
    """Respuesta del modelo por defecto, si se ha llegado a pedir."""


def _port(scheme: str, port: int | None) -> int:
    return port or (443 if scheme == "https" else 80)


def _route(s: LlmSettings) -> _Route:
    url = urlsplit(s.base_url or "")
    secure = url.scheme == "https"
    host, port = url.hostname or "", _port(url.scheme, url.port)
    proxy, source = s.proxy, "CM_LLM__PROXY" if s.proxy else None
    if proxy is None and not urllib.request.proxy_bypass(host):
        proxies = urllib.request.getproxies_environment()
        key = "https" if secure else "http"
        proxy = proxies.get(key) or proxies.get("all")
        source = f"{key.upper()}_PROXY" if proxies.get(key) else "ALL_PROXY"
    return _Route(host, port, secure, proxy, source if proxy else None)


# --- Pasos ---------------------------------------------------------------------------------


def check_config(s: LlmSettings) -> Done:
    if not s.base_url:
        raise StepFailed(
            "No hay URL del LLM.",
            "Define CM_LLM__BASE_URL, p. ej. https://litellm.empresa.local.",
            code="LLM-config",
        )
    url = urlsplit(s.base_url)
    if url.scheme not in {"http", "https"} or not url.hostname:
        raise StepFailed(
            f"URL del LLM no válida: «{s.base_url}».",
            "Usa http(s)://host[:puerto], sin la ruta de la API.",
            code="LLM-config",
        )
    if url.path.rstrip("/").endswith("/v1"):
        raise StepFailed(
            f"La URL termina en «/v1»: las peticiones irían a {s.base_url.rstrip('/')}/v1/….",
            f"Quita el /v1 de CM_LLM__BASE_URL: {s.base_url.rstrip('/')[: -len('/v1')]}",
            code="LLM-config",
        )
    if not s.model:
        raise StepFailed(
            "No hay modelo por defecto.",
            "Define CM_LLM__MODEL con el nombre del modelo en LiteLLM (model_name).",
            code="LLM-config",
        )
    if s.ca_file and not s.ca_file.is_file():
        raise StepFailed(
            f"No existe el fichero de CA «{s.ca_file}».",
            "CM_LLM__CA_FILE es una ruta dentro del contenedor: monta el fichero como volumen.",
            code="LLM-config",
        )
    warnings = []
    if not s.enabled:
        warnings.append("Las funciones con LLM están desactivadas (CM_LLM__ENABLED=false).")
    if not s.tls_verify:
        warnings.append("No se verifica el certificado del LLM (CM_LLM__TLS_VERIFY=false).")
    if s.api_key and url.scheme == "http" and not _is_internal(url.hostname):
        warnings.append("La clave viaja sin cifrar (http://): usa https://.")
    if not s.api_key:
        warnings.append("Sin clave (CM_LLM__API_KEY): solo vale si el LLM no la pide.")
    models = _models(s)
    return Done(
        f"{s.base_url}, modelo {s.model}"
        + (f" ({len(models)} modelos por caso de uso)" if len(models) > 1 else "")
        + f", política de datos {s.data_policy}.",
        warning=" ".join(warnings) or None,
    )


def _is_internal(host: str) -> bool:
    return "." not in host or host.endswith((".local", ".internal", ".lan")) or host == "localhost"


def _models(s: LlmSettings) -> dict[str, LlmUseCase]:
    """Modelo → primer caso de uso que lo usa (el de por defecto, ``TEST``)."""
    models: dict[str, LlmUseCase] = {}
    for model, use_case in (
        (s.model, LlmUseCase.TEST),
        (s.model_sql, LlmUseCase.SQL),
        (s.model_dashboard, LlmUseCase.DASHBOARD),
        (s.model_analysis, LlmUseCase.ANALYSIS),
    ):
        if model and model not in models:
            models[model] = use_case
    return models


def _route_step(r: _Route) -> Done:
    if r.proxy:
        return Done(f"Por el proxy {r.proxy} ({r.proxy_source}).")
    return Done("Directa, sin proxy.")


def _tls_context(s: LlmSettings) -> ssl.SSLContext:
    return tls_context(s.ca_file, s.ca_pem, verify=s.tls_verify)


def _status_failure(exc: LlmError, r: _Route, *, what: str) -> StepFailed:  # noqa: PLR0911 (un caso por estado HTTP)
    detail: dict[str, Any] = exc.detail or {}
    status = detail.get("status")
    error = str(detail.get("error") or "")
    message = f"{exc.message} {error}".strip()
    via_env = r.proxy is not None and r.proxy_source != "CM_LLM__PROXY"
    proxy_hint = (
        f" La petición va por el proxy de {r.proxy_source}: si el LLM es interno, añade "
        f"{r.host} a NO_PROXY."
        if via_env
        else ""
    )
    if status == HTTPStatus.UNAUTHORIZED:
        return StepFailed(
            message,
            "La clave no es válida o ha caducado: revisa CM_LLM__API_KEY (clave virtual de "
            "LiteLLM, sk-…).",
            code="LLM-401",
        )
    if status == HTTPStatus.FORBIDDEN:
        return StepFailed(
            message,
            "La clave no tiene permiso para esto (modelos o rutas permitidos en LiteLLM)."
            + proxy_hint,
            code="LLM-403",
        )
    if status == HTTPStatus.PROXY_AUTHENTICATION_REQUIRED:
        return StepFailed(
            message,
            "El proxy pide usuario y contraseña: ponlos en la URL del proxy "
            "(http://usuario:clave@proxy:3128) o salta el proxy con NO_PROXY.",
            code="PROXY-407",
        )
    if status == HTTPStatus.NOT_FOUND:
        return StepFailed(
            message,
            f"No hay una API compatible con OpenAI en esa URL ({what}). Revisa "
            "CM_LLM__BASE_URL: es la raíz del proxy LiteLLM, sin /v1." + proxy_hint,
            code="LLM-404",
        )
    if status == HTTPStatus.TOO_MANY_REQUESTS:
        return StepFailed(
            message,
            "Límite de peticiones o de gasto de la clave (presupuesto en LiteLLM).",
            code="LLM-429",
        )
    if status == HTTPStatus.BAD_REQUEST and "model" in error.lower():
        return StepFailed(
            message,
            "El modelo no existe o la clave no puede usarlo: revisa el nombre (model_name de "
            "LiteLLM) en CM_LLM__MODEL*.",
            code="LLM-modelo",
        )
    if isinstance(status, int) and status >= HTTPStatus.INTERNAL_SERVER_ERROR:
        return StepFailed(
            message,
            "El LLM (o el proxy) falla al atender la petición: revisa los logs de LiteLLM y que "
            "el modelo esté cargado." + proxy_hint,
            code=f"LLM-{status}",
        )
    if status is not None and "content_type" in detail:
        return StepFailed(
            f"Responde ({status}, {detail['content_type'] or 'sin tipo'}), pero no como una API "
            "compatible con OpenAI.",
            "Puede ser la interfaz web en lugar de la API, una página de inicio de sesión o un "
            "aviso del proxy. Revisa CM_LLM__BASE_URL." + proxy_hint,
            code="PROTOCOLO",
        )
    found = explain(message, Kind.LLM)
    return StepFailed(message, found.hint if found else None, code=found.code if found else None)


def _call[T](r: _Route, what: str, call: Callable[[], T]) -> T:
    try:
        result: T = call()
    except LlmTimeoutError as exc:
        raise StepFailed(
            exc.message,
            "Un modelo local puede tardar en cargarse la primera vez: prueba de nuevo, o sube "
            "CM_LLM__TIMEOUT_SECONDS.",
            code="LLM-tiempo",
        ) from exc
    except LlmError as exc:
        raise _status_failure(exc, r, what=what) from exc
    return result


def _api(client: LlmClient, r: _Route) -> Done:
    models: list[str] = _call(r, "GET /v1/models", client.models)
    shown = ", ".join(models[:_MODELS_SHOWN]) + ("…" if len(models) > _MODELS_SHOWN else "")
    return Done(
        f"API compatible con OpenAI. {len(models)} modelos disponibles"
        + (f": {shown}." if models else "."),
        value=models,
        detail={"models": models},
    )


def _check_models(s: LlmSettings, available: list[str]) -> Done:
    configured = list(_models(s))
    if not available:
        return Done(
            "La API no lista modelos.",
            warning="No se puede comprobar el nombre de los modelos: se prueba con una petición.",
        )
    wildcard = any("*" in m for m in available)
    missing = [m for m in configured if m not in available]
    if missing and not wildcard:
        raise StepFailed(
            f"No están entre los modelos de la clave: {', '.join(missing)}.",
            "Usa el nombre del modelo en LiteLLM (model_name), no el del proveedor. "
            f"Disponibles: {', '.join(available[:_MODELS_SHOWN])}.",
            code="LLM-modelo",
        )
    return Done(
        f"Configurados: {', '.join(configured)}.",
        warning=f"No aparecen con su nombre: {', '.join(missing)} (hay rutas con comodín)."
        if missing
        else None,
    )


_EXPIRY_WARNING = timedelta(days=7)
_BUDGET_WARNING = 0.9
_CHARS_PER_TOKEN = 4


def _expiry(expires: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(expires)
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _check_key(info: KeyInfo, now: datetime) -> Done:
    """Clave virtual de LiteLLM: bloqueo, caducidad y presupuesto."""
    if info.blocked:
        raise StepFailed(
            "La clave está bloqueada en LiteLLM.",
            "Desbloquéala o crea otra en LiteLLM.",
            code="LLM-clave",
        )
    parts = ["Clave válida"]
    warnings: list[str] = []
    when = _expiry(info.expires) if info.expires else None
    if when is not None:
        if when <= now:
            raise StepFailed(
                f"La clave caducó el {when:%Y-%m-%d}.",
                "Renueva la clave en LiteLLM y cámbiala aquí.",
                code="LLM-clave",
            )
        parts.append(f"caduca el {when:%Y-%m-%d}")
        if when - now < _EXPIRY_WARNING:
            warnings.append(f"La clave caduca el {when:%Y-%m-%d}: renuévala antes.")
    if info.max_budget is not None:
        spend = info.spend or 0
        if spend >= info.max_budget:
            raise StepFailed(
                f"Presupuesto agotado: {spend:.2f} de {info.max_budget:.2f}.",
                "Sube el presupuesto de la clave en LiteLLM (max_budget).",
                code="LLM-429",
            )
        parts.append(f"gasto {spend:.2f} de {info.max_budget:.2f}")
        if spend >= info.max_budget * _BUDGET_WARNING:
            warnings.append("Ha gastado más del 90 % del presupuesto de la clave.")
    elif info.spend is not None:
        parts.append(f"gasto {info.spend:.2f}, sin límite")
    if info.models:
        parts.append(f"modelos permitidos: {', '.join(info.models[:_MODELS_SHOWN])}")
    return Done(
        "; ".join(parts) + ".",
        warning=" ".join(warnings) or None,
        detail={"models": info.models, "spend": info.spend, "max_budget": info.max_budget},
    )


def _check_limits(s: LlmSettings, info: dict[str, ModelInfo]) -> Done:
    """``max_tokens`` y el contexto del análisis caben en los límites de cada modelo."""
    configured = list(_models(s))
    known = [info[m] for m in configured if m in info]
    if not known:
        return Done(
            "El servidor no da los límites de los modelos configurados.",
            warning="No se puede comprobar si max_tokens y el contexto caben en el modelo.",
        )
    context = s.limits().context_chars // _CHARS_PER_TOKEN
    problems: list[str] = []
    shown: list[str] = []
    for m in known:
        limits = []
        if m.max_input_tokens:
            limits.append(f"entrada {m.max_input_tokens}")
            if context + s.max_tokens > m.max_input_tokens:
                problems.append(
                    f"{m.name}: el contexto del análisis (≈{context} tokens) más max_tokens "
                    f"({s.max_tokens}) supera su entrada ({m.max_input_tokens}); baja "
                    "context_chars"
                )
        if m.max_output_tokens:
            limits.append(f"salida {m.max_output_tokens}")
            if s.max_tokens > m.max_output_tokens:
                problems.append(
                    f"{m.name}: max_tokens ({s.max_tokens}) supera su salida "
                    f"({m.max_output_tokens})"
                )
        shown.append(f"{m.name} ({', '.join(limits) or 'sin límites'})")
    return Done(
        f"Límites: {'; '.join(shown)}.",
        warning=". ".join(problems) + "." if problems else None,
    )


def _chat(client: LlmClient, r: _Route, use_case: LlmUseCase, user: str | None) -> Done:
    reply: LlmReply = _call(
        r,
        "POST /v1/chat/completions",
        lambda: client.chat(_PROBE, use_case=use_case, user=user, max_tokens=10),
    )
    tokens = f", {reply.total_tokens} tokens" if reply.total_tokens is not None else ""
    return Done(
        f"Responde «{reply.content.strip()[:60]}» en {reply.duration_ms} ms (modelo "
        f"{reply.model}{tokens}).",
        value=reply,
    )


# --- Modelos del servidor ------------------------------------------------------------------


@dataclass(slots=True)
class ServerModels:
    models: list[ModelInfo]
    error: str | None = None
    hint: str | None = None


def list_models(s: LlmSettings, *, transport: httpx2.BaseTransport | None = None) -> ServerModels:
    """Modelos que ofrece el servidor a la clave, con sus límites si es LiteLLM."""
    if not s.base_url:
        return ServerModels([], "Falta la URL del servidor.")
    client = LlmClient(s.model_copy(update={"enabled": True}), transport=transport)
    try:
        names = client.models()
    except LlmError as exc:
        failure = _status_failure(exc, _route(s), what="GET /v1/models")
        return ServerModels([], failure.message, failure.hint)
    info = client.model_info() or {}
    return ServerModels([info.get(n) or ModelInfo(n) for n in sorted(names)])


# --- Diagnóstico ---------------------------------------------------------------------------


def diagnose_llm(
    s: LlmSettings, *, user: str | None = None, transport: httpx2.BaseTransport | None = None
) -> LlmDiagnosis:
    d = Diagnosis(Kind.LLM)
    out = LlmDiagnosis(d)
    d.run("config", "Configuración", lambda: check_config(s))
    if d.stopped:
        return out
    r = _route(s)
    d.run("route", "Ruta", lambda: _route_step(r))
    target_host, target_port = r.host, r.port
    if r.proxy:
        proxy = urlsplit(r.proxy)
        target_host, target_port = proxy.hostname or "", _port(proxy.scheme, proxy.port)
    timeout = min(s.timeout_seconds, 15)
    d.run("dns", "Resolución DNS", lambda: resolve(target_host, target_port))
    d.run("tcp", "Conexión TCP", lambda: tcp(target_host, target_port, timeout))
    if r.secure and not r.proxy:
        context = _tls_context(s)
        d.run(
            "tls",
            "TLS",
            lambda: tls(
                lambda: connect_tcp(r.host, r.port, timeout), r.host, context, verify=s.tls_verify
            ),
        )
    elif not r.secure:
        d.skip("tls", "TLS", "Sin cifrar (http://).")
    else:
        d.skip("tls", "TLS", "Lo negocia el cliente a través del proxy.")
    # Para probar aunque las funciones estén desactivadas (la configuración ya lo avisa).
    client = LlmClient(s.model_copy(update={"enabled": True}), transport=transport)
    available = d.run("api", "API", lambda: _api(client, r))
    if available is not None:
        d.run("models", "Modelos", lambda: _check_models(s, available))
        key = client.key_info() if not d.stopped else None
        if key is not None:
            now = datetime.now(UTC)
            d.run("key", "Clave", lambda: _check_key(key, now))
        elif not d.stopped:
            d.skip("key", "Clave", "El servidor no da datos de la clave (solo LiteLLM).")
        info = client.model_info() if not d.stopped else None
        if info is not None:
            d.run("limits", "Límites de los modelos", lambda: _check_limits(s, info))
        elif not d.stopped:
            d.skip(
                "limits", "Límites de los modelos", "El servidor no da los límites (solo LiteLLM)."
            )
    for model, use_case in _models(s).items():
        step = "chat" if use_case == LlmUseCase.TEST else f"chat_{use_case}"
        reply = d.run(
            step, f"Respuesta de {model}", functools.partial(_chat, client, r, use_case, user)
        )
        if use_case == LlmUseCase.TEST:
            out.reply = reply
    return out
