from __future__ import annotations

import time
from unittest.mock import MagicMock

from starlette.requests import Request

from cuadro_mando.audit import AuditAction, AuditContext, AuditObjectType, record
from cuadro_mando.db.models import AuditEvent


def _request(headers: dict[str, str], **state: object) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": ("10.0.0.5", 1234),
            "state": dict(state),
        }
    )


def test_contexto_de_la_peticion_recorta_el_user_agent() -> None:
    contexto = AuditContext.of(
        _request({"User-Agent": "x" * 1000}, request_id="abc", started_at=1.5)
    )

    assert contexto == AuditContext(
        client_ip="10.0.0.5", user_agent="x" * 400, request_id="abc", started_at=1.5
    )


def test_contexto_sin_datos_de_peticion() -> None:
    assert AuditContext.of(_request({})) == AuditContext(client_ip="10.0.0.5")


def test_record_calcula_la_duracion_y_normaliza_el_objeto() -> None:
    db = MagicMock()
    contexto = AuditContext(started_at=time.perf_counter() - 0.25)

    evento = record(
        db,
        AuditAction.ROLE_DELETE,
        contexto,
        username="sistema",
        object_type=AuditObjectType.ROLE,
        object_id=42,
        object_name="r" * 300,
        detail={},
    )

    db.add.assert_called_once_with(evento)
    assert isinstance(evento, AuditEvent)
    assert evento.duration_ms is not None
    assert evento.duration_ms >= 250
    assert (evento.username, evento.user_id, evento.result) == ("sistema", None, "success")
    assert (evento.object_id, len(evento.object_name or "")) == ("42", 200)
    assert evento.detail is None
