"""Asistente de cuadros de mando con una tabla interna real y un LLM simulado."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.config import LlmDataPolicy, Settings
from cuadro_mando.db.models import AuditEvent
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_dashboards import create_ventas
from tests.integration.api.test_llm import llm_settings
from tests.support.containers import DbParams
from tests.support.fake_llm import FakeLlm, completion, fake_llm

AddUser = Callable[..., int]
AddRole = Callable[..., int]


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def settings(internal_db: DbParams, redis_url: str, tmp_path: Path, llm: FakeLlm) -> Settings:
    return llm_settings(internal_db, redis_url, tmp_path, llm)


@pytest.fixture
def ventas(client: TestClient, add_user: AddUser, add_role: AddRole) -> dict[str, Any]:
    return create_ventas(client, add_user, add_role)


def _propuesta(spec: dict[str, Any]) -> dict[str, Any]:
    return completion(
        json.dumps(
            {
                "name": "Ventas por provincia",
                "description": "Importe y reparto por provincia.",
                "explanation": "Un KPI con el total y un ranking por provincia.",
                "spec": spec,
            }
        )
    )


def _spec(dataset: int, columna: str = "importe") -> dict[str, Any]:
    return {
        "components": [
            {
                "id": "total",
                "type": "kpi",
                "title": "Importe total",
                "position": {"x": 0, "y": 0, "w": 3, "h": 2},
                "data": {"dataset_id": dataset, "measures": [{"func": "sum", "column": columna}]},
            },
            {
                "id": "ranking",
                "type": "bar",
                "title": "Por provincia",
                "position": {"x": 0, "y": 2, "w": 6, "h": 4},
                "data": {
                    "dataset_id": dataset,
                    "dimensions": ["provincia"],
                    "measures": [{"func": "sum", "column": "importe"}],
                },
                "options": {"horizontal": True},
            },
        ],
        "filters": [
            {
                "id": "provincia",
                "label": "Provincia",
                "type": "values",
                "targets": [{"component_id": "ranking", "column": "provincia"}],
                "source": {"dataset_id": dataset, "column": "provincia"},
                "default": [],
            }
        ],
    }


def test_propone_un_cuadro_valido_que_se_puede_crear(
    client: TestClient,
    ventas: dict[str, Any],
    llm: FakeLlm,
    migrated_engine: Engine,
) -> None:
    dataset = ventas["dataset_id"]
    llm.reply(_propuesta(_spec(dataset)))
    respuesta = client.post(
        "/api/v1/assistant/dashboard",
        json={"prompt": "Ventas por provincia", "dataset_ids": [dataset]},
    )
    assert respuesta.status_code == 200, respuesta.text
    body = respuesta.json()
    assert body["name"] == "Ventas por provincia"
    assert body["issues"] == []
    assert body["attempts"] == 1
    assert [c["id"] for c in body["spec"]["components"]] == ["total", "ranking"]

    # Al LLM llegan las columnas, no las filas.
    usuario = llm.last.body["messages"][1]["content"]
    assert f"Dataset {dataset}: Ventas" in usuario
    assert "provincia (string) — Provincia" in usuario
    assert "Valencia" not in usuario

    # No se ha creado nada; la propuesta se guarda tal cual como borrador.
    assert client.get("/api/v1/dashboards").json() == []
    creado = client.post(
        "/api/v1/dashboards",
        json={"name": body["name"], "description": body["description"], "spec": body["spec"]},
    )
    assert creado.status_code == 201, creado.text

    with Session(migrated_engine) as db:
        evento = db.scalars(select(AuditEvent).where(AuditEvent.action == "llm.request")).one()
    assert evento.detail is not None
    assert evento.detail["use_case"] == "dashboard"
    assert evento.detail["datasets"] == 1


def test_corrige_una_propuesta_invalida(
    client: TestClient,
    ventas: dict[str, Any],
    llm: FakeLlm,
) -> None:
    dataset = ventas["dataset_id"]
    llm.reply(_propuesta(_spec(dataset, columna="ventas_totales")))
    llm.reply(_propuesta(_spec(dataset)))
    body = client.post(
        "/api/v1/assistant/dashboard",
        json={"prompt": "Ventas por provincia", "dataset_ids": [dataset]},
    ).json()
    assert body["attempts"] == 2
    assert body["issues"] == []
    correccion = llm.last.body["messages"]
    assert [m["role"] for m in correccion] == ["system", "user", "assistant", "user"]
    assert "no tiene la columna «ventas_totales»" in correccion[3]["content"]


def test_sin_correccion_valida(
    client: TestClient,
    ventas: dict[str, Any],
    llm: FakeLlm,
) -> None:
    dataset = ventas["dataset_id"]
    peticion = {"prompt": "Ventas por provincia", "dataset_ids": [dataset]}

    # Dos respuestas sin especificación: 502 con los problemas.
    llm.reply(completion("No puedo."))
    llm.reply(completion("Sigo sin poder."))
    fallo = client.post("/api/v1/assistant/dashboard", json=peticion)
    assert fallo.status_code == 502
    assert fallo.json()["error"]["detail"] == {"issues": ["La respuesta no es un objeto JSON"]}

    # Una especificación con columnas erróneas se devuelve con los problemas para el editor.
    llm.reply(_propuesta(_spec(dataset, columna="x")))
    llm.reply(_propuesta(_spec(dataset, columna="y")))
    revisar = client.post("/api/v1/assistant/dashboard", json=peticion).json()
    assert revisar["issues"] == [f"total: el dataset {dataset} no tiene la columna «y»"]


def test_permisos_y_datasets(
    client: TestClient,
    ventas: dict[str, Any],
    llm: FakeLlm,
    add_user: AddUser,
) -> None:
    assert (
        client.post(
            "/api/v1/assistant/dashboard", json={"prompt": "Ventas", "dataset_ids": [999999]}
        ).status_code
        == 404
    )
    add_user("lector")
    login(client, "lector", USER_PASSWORD)
    prohibido = client.post(
        "/api/v1/assistant/dashboard",
        json={"prompt": "Ventas", "dataset_ids": [ventas["dataset_id"]]},
    )
    assert prohibido.status_code == 403
    assert llm.requests == []


def test_modo_local_envia_valores_de_ejemplo(
    client: TestClient,
    ventas: dict[str, Any],
    llm: FakeLlm,
    settings: Settings,
    migrated_engine: Engine,
) -> None:
    settings.llm.data_policy = LlmDataPolicy.LOCAL
    dataset = ventas["dataset_id"]
    peticion = {"prompt": "Ventas por provincia", "dataset_ids": [dataset]}

    llm.reply(_propuesta(_spec(dataset)))
    body = client.post("/api/v1/assistant/dashboard", json=peticion).json()
    assert body["example_datasets"] == 1
    usuario = llm.last.body["messages"][1]["content"]
    (linea,) = [li for li in usuario.splitlines() if li.strip().startswith("provincia ")]
    assert linea.startswith("  provincia (string) — Provincia; ejemplos: ")
    assert {"Valencia", "Alicante", "Castellón"} <= set(linea.split(": ")[1].split(", "))

    # Enmascarada, la columna no lleva ejemplos; si el dataset lo prohíbe, ninguna.
    url = f"/api/v1/datasets/{dataset}/security/llm"
    assert client.put(url, json={"allowed": None, "masked_columns": ["provincia"]}).is_success
    llm.reply(_propuesta(_spec(dataset)))
    assert client.post("/api/v1/assistant/dashboard", json=peticion).json()["example_datasets"] == 0
    assert "Valencia" not in llm.last.body["messages"][1]["content"]

    assert client.put(url, json={"allowed": False, "masked_columns": []}).is_success
    llm.reply(_propuesta(_spec(dataset)))
    assert client.post("/api/v1/assistant/dashboard", json=peticion).json()["example_datasets"] == 0
    assert "Valencia" not in llm.last.body["messages"][1]["content"]

    with Session(migrated_engine) as db:
        eventos = db.scalars(select(AuditEvent).where(AuditEvent.action == "llm.request")).all()
    assert [e.detail["example_datasets"] for e in eventos if e.detail] == [1, 0, 0]
