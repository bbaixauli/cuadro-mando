"""Middleware de contexto de petición: identificador, log de acceso y errores no controlados."""

from __future__ import annotations

import re
import time
import uuid
from http import HTTPStatus

import structlog
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from cuadro_mando.api.errors import error_response

REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

log = structlog.get_logger("cuadro_mando.http")


class RequestContextMiddleware:
    """Asigna un ``request_id`` (propagado si llega en ``X-Request-ID`` y es válido), lo añade a
    los logs y a la respuesta, registra cada petición y convierte las excepciones no controladas
    en un 500 con el formato común (sin detalles internos)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = incoming if _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        request.state.request_id = request_id
        start = time.perf_counter()
        request.state.started_at = start
        status_code = HTTPStatus.INTERNAL_SERVER_ERROR.value
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception:
                log.exception("error_no_controlado", method=request.method, path=request.url.path)
                if response_started:
                    raise
                response = error_response(
                    request, HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", "Error interno"
                )
                await response(scope, receive, send_wrapper)
            finally:
                log.info(
                    "peticion",
                    method=request.method,
                    path=request.url.path,
                    status=status_code,
                    duration_ms=round((time.perf_counter() - start) * 1000, 1),
                    client=request.client.host if request.client else None,
                )
