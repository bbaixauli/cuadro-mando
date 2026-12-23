"""Aplanado de los eventos de auditoría en el dataset de uso."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from cuadro_mando.datasets.system import AUDIT_COLUMNS, audit_row, category
from cuadro_mando.db.models import AuditEvent

pytestmark = pytest.mark.unit

MADRID = ZoneInfo("Europe/Madrid")


def _evento(**kwargs: object) -> AuditEvent:
    valores: dict[str, object] = {
        "occurred_at": dt.datetime(2026, 12, 22, 23, 30, tzinfo=dt.UTC),
        "username": "ana",
        "action": "dataset.export",
        "result": "success",
        "object_type": "dataset",
        "object_id": "7",
        "object_name": "Ventas",
        "duration_ms": 120,
        "detail": {"format": "xlsx", "rows": 1500},
    } | kwargs
    return AuditEvent(**valores)


def test_fila_con_el_detalle_aplanado_y_el_dia_local() -> None:
    fila = audit_row(_evento(), MADRID)
    assert set(fila) == {c.name for c in AUDIT_COLUMNS}
    # 23:30 UTC ya es el día siguiente en Madrid.
    assert fila["day"] == dt.date(2026, 12, 23)
    assert (fila["category"], fila["format"], fila["rows"]) == ("Descarga", "xlsx", 1500)
    assert fila["http_status"] is None


def test_llamadas_ejecuciones_y_errores() -> None:
    llamada = audit_row(
        _evento(action="api.call", result="failure", detail={"status": 404, "rows": "x"}),
        MADRID,
    )
    assert (llamada["category"], llamada["http_status"], llamada["rows"]) == ("API", 404, None)
    fallo = audit_row(
        _evento(action="auth.login", result="failure", detail={"reason": "invalid_credentials"}),
        MADRID,
    )
    assert fallo["error"] == "invalid_credentials"
    sin_detalle = audit_row(_evento(action="query.execute", detail=None), MADRID)
    assert (sin_detalle["category"], sin_detalle["format"]) == ("Ejecución", None)


@pytest.mark.parametrize(
    ("accion", "tipo"),
    [
        ("dashboard.view", "Visualización"),
        ("auth.logout", "Acceso"),
        ("role.create", "Administración"),
    ],
)
def test_tipos_de_uso(accion: str, tipo: str) -> None:
    assert category(accion) == tipo
