"""Middleware de contexto de petición: identificador, log de acceso, auditoría de las llamadas con
token y errores no controlados."""

from __future__ import annotations

import re
import time
import uuid
from http import HTTPStatus
from typing import Any

import anyio
import structlog
from sqlalchemy.orm import Session, sessionmaker
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from cuadro_mando.api.deps import current_settings
from cuadro_mando.api.errors import error_response
from cuadro_mando.audit import AuditAction, AuditContext, AuditObjectType, record, result_for_status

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
                api_call = getattr(request.state, "api_call", None)
                if api_call is not None:
                    await _audit_api_call(request, api_call, status_code)
                log.info(
                    "peticion",
                    method=request.method,
                    path=request.url.path,
                    status=status_code,
                    duration_ms=round((time.perf_counter() - start) * 1000, 1),
                    client=request.client.host if request.client else None,
                )


def _record_api_call(request: Request, call: dict[str, Any], status_code: int) -> None:
    settings = current_settings(request.app.state)
    if not settings.audit.api_calls:
        return
    factory: sessionmaker[Session] = request.app.state.session_factory
    with factory() as db, db.begin():
        event = record(
            db,
            AuditAction.API_CALL,
            AuditContext.of(request),
            username=call["username"],
            result=result_for_status(status_code),
            object_type=AuditObjectType.TOKEN,
            object_id=call["token_id"],
            object_name=call["token_name"],
            detail={
                "method": request.method,
                "path": request.url.path,
                "status": status_code,
                "token": call["token_prefix"],
            },
        )
        event.user_id = call["user_id"]


async def _audit_api_call(request: Request, call: dict[str, Any], status_code: int) -> None:
    """Registra la llamada con token en su propia transacción (la de la petición ya terminó)."""
    try:
        await anyio.to_thread.run_sync(_record_api_call, request, call, status_code)
    except Exception:
        log.exception("auditoria_llamada_api")
