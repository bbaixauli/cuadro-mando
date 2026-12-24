"""Prueba por pasos de una fuente REST: token OAuth2 (si lo usa) y una petición de prueba."""

from __future__ import annotations

import time
from urllib.parse import urljoin

import httpx2

from cuadro_mando.connectors.rest import RestAuth, RestError, RestSource, Session
from cuadro_mando.diagnostics import Step, StepStatus
from cuadro_mando.diagnostics.databases import ProbeResult

HTTP_ERROR = 400
UNAUTHORIZED = {401, 403}


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


def probe_rest(
    source: RestSource,
    path: str = "",
    *,
    with_credentials: bool = True,
    transport: httpx2.BaseTransport | None = None,
) -> ProbeResult:
    """Pide ``path`` a la fuente.

    Sin credenciales (prueba del servidor) basta con que responda: un 401 o 403 es un aviso, no
    un fallo. Con ellas, la respuesta debe ser correcta.
    """
    begin = time.perf_counter()
    steps: list[Step] = []
    url = urljoin(source.base_url.rstrip("/") + "/", path.lstrip("/"))
    if not with_credentials:
        source = RestSource(
            source.base_url,
            proxy=source.proxy,
            tls_verify=source.tls_verify,
            ca_cert=source.ca_cert,
            headers=source.headers,
            timeout_seconds=source.timeout_seconds,
        )
    with Session(source, transport=transport) as session:
        if source.auth == RestAuth.OAUTH2:
            start = time.perf_counter()
            try:
                session.token()
                steps.append(
                    Step(
                        "token",
                        "Token OAuth2",
                        StepStatus.OK,
                        "Token obtenido",
                        duration_ms=_ms(start),
                    )
                )
            except RestError as exc:
                steps.append(
                    Step(
                        "token",
                        "Token OAuth2",
                        StepStatus.FAILED,
                        str(exc),
                        hint="Revisa la URL del token, el client_id, el secreto y el ámbito.",
                        duration_ms=_ms(start),
                    )
                )
                steps.append(Step("request", "Petición de prueba", StepStatus.SKIPPED))
                return _result(steps, begin)
        start = time.perf_counter()
        version = None
        try:
            if with_credentials:
                response = session.request("GET", url)  # falla con >= 400 y lo explica
            else:
                response = session.client.request("GET", url, headers=dict(source.headers))
            version = f"HTTP {response.status_code}"
            if response.status_code in UNAUTHORIZED and not with_credentials:
                status, message = (
                    StepStatus.WARNING,
                    f"La fuente responde ({version}) y pide credenciales",
                )
                hint: str | None = "Prueba la conexión, que usa la credencial."
            elif response.status_code >= HTTP_ERROR:
                status, message = StepStatus.FAILED, f"La fuente respondió {version}"
                hint = "Revisa la URL base y la ruta de prueba."
            else:
                status, message, hint = StepStatus.OK, f"La fuente responde ({version})", None
            steps.append(
                Step(
                    "request",
                    "Petición de prueba",
                    status,
                    message,
                    hint=hint,
                    duration_ms=_ms(start),
                )
            )
        except (RestError, httpx2.HTTPError) as exc:
            steps.append(
                Step(
                    "request",
                    "Petición de prueba",
                    StepStatus.FAILED,
                    str(exc) or type(exc).__name__,
                    hint=_hint(exc),
                    duration_ms=_ms(start),
                )
            )
    return _result(steps, begin, version)


def _hint(exc: Exception) -> str | None:
    text = str(exc).lower()
    if "certificate" in text or "ssl" in text:
        return "El certificado de la fuente no es válido para esta CA: añade la CA de la fuente."
    if "proxy" in text:
        return "Revisa el proxy de la fuente."
    if isinstance(exc, httpx2.ConnectError):
        return "Revisa la URL base y que el servidor sea accesible desde la aplicación."
    return None


def _result(steps: list[Step], begin: float, version: str | None = None) -> ProbeResult:
    failure = next((s for s in steps if s.status == StepStatus.FAILED), None)
    return ProbeResult(
        ok=failure is None,
        duration_ms=_ms(begin),
        server_version=version,
        error=failure.message if failure else None,
        hint=failure.hint if failure else None,
        steps=steps,
    )
