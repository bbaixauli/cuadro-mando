"""API de LLM: estado de las funciones, prueba de conexión y auditoría de uso."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.config import Settings
from cuadro_mando.db.models import AuditEvent
from tests.integration.api.conftest import MASTER_KEY, USER_PASSWORD, login
from tests.support.containers import DbParams
from tests.support.fake_llm import FakeLlm, completion, fake_llm
from tests.unit.api.conftest import make_settings

AddUser = Callable[..., int]
AddRole = Callable[..., int]


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


def llm_settings(
    internal_db: DbParams, redis_url: str, tmp_path: Path, llm: FakeLlm, **extra: Any
) -> Settings:
    """Configuración de las pruebas de API con el LLM simulado (también para otros módulos).

    ``extra`` añade o cambia ajustes de ``CM_LLM__*`` (p. ej. ``data_policy``)."""
    return make_settings(
        database={"url": internal_db.sqlalchemy_url},
        redis={"url": redis_url},
        secrets={"master_key": MASTER_KEY},
        storage={"path": tmp_path / "datasets"},
        llm={
            "enabled": True,
            "base_url": llm.url,
            "api_key": "sk-prueba",
            "model": "general",
            "model_sql": "sql-coder",
            **extra,
        },
    )


@pytest.fixture
def settings(internal_db: DbParams, redis_url: str, tmp_path: Path, llm: FakeLlm) -> Settings:
    return llm_settings(internal_db, redis_url, tmp_path, llm)


def _llm_events(engine: Engine) -> list[AuditEvent]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(AuditEvent).where(AuditEvent.action == "llm.request").order_by(AuditEvent.id)
            )
        )


def test_estado(client: TestClient, add_user: AddUser) -> None:
    assert client.get("/api/v1/llm/status").status_code == 401
    add_user("ana")
    login(client, "ana", USER_PASSWORD)
    assert client.get("/api/v1/llm/status").json() == {
        "enabled": True,
        "use_cases": {"sql": True, "dashboard": True, "analysis": True},
        "data": {
            "policy": "strict",
            "datasets_allowed_by_default": False,
            "sample_rows": 20,
            "component_rows": 50,
            "example_values": 0,
        },
    }


def test_prueba_de_conexion_auditada(
    client: TestClient,
    add_user: AddUser,
    add_role: AddRole,
    llm: FakeLlm,
    migrated_engine: Engine,
) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)
    assert client.post("/api/v1/llm/test").status_code == 403
    assert llm.requests == []

    add_role("Integración", ["connections.manage"], users=[add_user("admin-llm")])
    login(client, "admin-llm", USER_PASSWORD)
    llm.reply(completion("OK", model="general-2026", prompt_tokens=20, completion_tokens=1))
    respuesta = client.post("/api/v1/llm/test")
    assert respuesta.status_code == 200, respuesta.text
    body = respuesta.json()
    assert body["model"] == "general-2026"
    assert body["reply"] == "OK"
    assert body["total_tokens"] == 21
    assert llm.last.body["user"] == "admin-llm"
    assert llm.last.body["model"] == "general"

    # Fallo del LLM: 502 con el formato común, y queda auditado igualmente.
    llm.reply({"error": {"message": "Invalid key"}}, status=401)
    fallo = client.post("/api/v1/llm/test")
    assert fallo.status_code == 502
    assert fallo.json()["error"]["code"] == "llm_error"

    ok, ko = _llm_events(migrated_engine)
    assert ok.username == "admin-llm"
    assert ok.result == "success"
    assert ok.detail is not None
    assert ok.detail["use_case"] == "test"
    assert ok.detail["model"] == "general-2026"
    assert ok.detail["total_tokens"] == 21
    assert "OK" not in str(ok.detail.values())  # el contenido no se guarda
    assert ko.result == "failure"
    assert ko.detail is not None
    assert ko.detail["model"] == "general"
    assert "401" in ko.detail["error"]


def test_desactivado(
    client: TestClient, add_user: AddUser, add_role: AddRole, settings: Settings, llm: FakeLlm
) -> None:
    settings.llm.enabled = False
    add_role("Integración", ["connections.manage"], users=[add_user("admin-llm")])
    login(client, "admin-llm", USER_PASSWORD)
    assert client.get("/api/v1/llm/status").json()["enabled"] is False
    respuesta = client.post("/api/v1/llm/test")
    assert respuesta.status_code == 503
    assert respuesta.json()["error"]["code"] == "llm_disabled"
    assert llm.requests == []
