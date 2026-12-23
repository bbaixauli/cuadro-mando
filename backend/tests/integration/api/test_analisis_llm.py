"""Análisis con LLM de datasets y cuadros: envío permitido, enmascarado, límites y auditoría."""

from __future__ import annotations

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
from tests.integration.api.test_dashboards import VENTAS, create_ventas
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


def _permitir(c: TestClient, dataset: int, enmascaradas: list[str] | None = None) -> Any:
    respuesta = c.put(
        f"/api/v1/datasets/{dataset}/security/llm",
        json={"allowed": True, "masked_columns": enmascaradas or []},
    )
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


def _eventos(engine: Engine, accion: str) -> list[AuditEvent]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(AuditEvent).where(AuditEvent.action == accion).order_by(AuditEvent.id)
            )
        )


def test_analisis_de_dataset(
    client: TestClient, ventas: dict[str, Any], llm: FakeLlm, migrated_engine: Engine
) -> None:
    dataset = ventas["dataset_id"]
    url = f"/api/v1/assistant/analysis/datasets/{dataset}"

    # Sin permitirlo en el dataset, no se envía nada.
    denegado = client.post(url, json={})
    assert denegado.status_code == 403
    assert denegado.json()["error"]["code"] == "llm_not_allowed"
    assert llm.requests == []
    assert client.get(f"/api/v1/datasets/{dataset}").json()["llm_allowed"] is False

    assert (
        client.put(
            f"/api/v1/datasets/{dataset}/security/llm",
            json={"allowed": True, "masked_columns": ["no_existe"]},
        ).status_code
        == 422
    )
    seguridad = _permitir(client, dataset, ["importe"])
    assert seguridad["llm"] == {
        "allowed": True,
        "masked_columns": ["importe"],
        "effective": True,
        "default": False,
        "policy": "strict",
    }
    assert client.get(f"/api/v1/datasets/{dataset}").json()["llm_allowed"] is True

    llm.reply(completion("## Resumen\nValencia concentra las ventas.", model="analista"))
    respuesta = client.post(url, json={"question": "¿Dónde se vende más?"})
    assert respuesta.status_code == 200, respuesta.text
    body = respuesta.json()
    assert body["analysis"] == "## Resumen\nValencia concentra las ventas."
    assert body["model"] == "analista"
    assert body["sent"]["rows"] == 5
    assert body["sent"]["masked"] == ["importe"]
    assert body["sent"]["sample_rows"] == 5
    assert "importe" not in body["sent"]["columns"]

    peticion = llm.last.body
    assert peticion["model"] == "general"  # sin modelo propio para el análisis
    usuario = peticion["messages"][1]["content"]
    assert f"# Dataset «{VENTAS['name']}»" in usuario
    assert "Valencia (2)" in usuario
    assert "Pregunta: ¿Dónde se vende más?" in usuario
    assert "1000" not in usuario  # importe enmascarado: ni estadísticas ni muestra

    (configuracion,) = _eventos(migrated_engine, "dataset.security")
    assert configuracion.detail == {"llm_allowed": True, "llm_masked_columns": ["importe"]}
    (analisis,) = _eventos(migrated_engine, "llm.request")
    assert analisis.object_type == "dataset"
    assert analisis.detail is not None
    assert analisis.detail["use_case"] == "analysis"
    assert analisis.detail["rows"] == 5
    assert analisis.detail["masked"] == ["importe"]
    assert analisis.detail["question"] is True


def test_analisis_de_cuadro(
    client: TestClient, ventas: dict[str, Any], llm: FakeLlm, migrated_engine: Engine
) -> None:
    dataset = ventas["dataset_id"]
    otra = client.post("/api/v1/tables", json={**VENTAS, "name": "Nóminas"}).json()
    spec = {
        "components": [
            {
                "id": "provincias",
                "type": "bar",
                "title": "Por provincia",
                "data": {
                    "dataset_id": dataset,
                    "dimensions": ["provincia"],
                    "measures": [{"func": "sum", "column": "importe", "label": "Importe"}],
                },
            },
            {
                "id": "nominas",
                "type": "table",
                "title": "Nóminas",
                "data": {"dataset_id": otra["dataset_id"]},
            },
            {"id": "nota", "type": "text", "text": "Datos de marzo"},
        ],
        "filters": [
            {
                "id": "provincia",
                "label": "Provincia",
                "type": "values",
                "targets": [{"component_id": "provincias", "column": "provincia"}],
            }
        ],
    }
    cuadro = client.post("/api/v1/dashboards", json={"name": "Comercial", "spec": spec}).json()
    url = f"/api/v1/assistant/analysis/dashboards/{cuadro['id']}?draft=true"

    assert client.post(url, json={}).status_code == 403  # ningún dataset lo permite

    _permitir(client, dataset)
    respuesta = client.post(url, json={"values": {"provincia": ["Valencia", "Alicante"]}})
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["sent"]["skipped"] == ["Nóminas"]
    usuario = llm.last.body["messages"][1]["content"]
    assert 'Filtros aplicados: Provincia: ["Valencia", "Alicante"].' in usuario
    assert "| Provincia | Importe |" in usuario
    assert "| Valencia | 150 |" in usuario
    assert "Castellón" not in usuario  # filtrado por el valor del filtro
    assert "Datos de marzo" in usuario
    assert "Componentes no incluidos (sus datos no se pueden enviar al LLM): Nóminas." in usuario

    # Con la columna de la medida enmascarada, la medida no se envía.
    _permitir(client, dataset, ["importe"])
    enmascarado = client.post(url, json={}).json()
    assert enmascarado["sent"]["masked"] == ["importe"]
    assert "| Provincia |\n" in llm.last.body["messages"][1]["content"]

    (evento, _) = _eventos(migrated_engine, "llm.request")
    assert evento.object_type == "dashboard"
    assert evento.object_id == str(cuadro["id"])


def test_permisos_y_desactivado(
    client: TestClient,
    ventas: dict[str, Any],
    llm: FakeLlm,
    add_user: AddUser,
    settings: Settings,
) -> None:
    dataset = ventas["dataset_id"]
    _permitir(client, dataset)
    url = f"/api/v1/assistant/analysis/datasets/{dataset}"

    settings.llm.model = None
    apagado = client.post(url, json={})
    assert apagado.status_code == 503
    settings.llm.model = "general"

    add_user("curioso")
    login(client, "curioso", USER_PASSWORD)
    assert client.post(url, json={}).status_code in {403, 404}
    assert client.put(
        f"/api/v1/datasets/{dataset}/security/llm", json={"allowed": False}
    ).status_code in {403, 404}
    assert llm.requests == []


def test_modo_local_permite_por_defecto(
    client: TestClient, ventas: dict[str, Any], llm: FakeLlm, settings: Settings
) -> None:
    settings.llm.data_policy = LlmDataPolicy.LOCAL
    settings.llm.sample_rows = 3
    dataset = ventas["dataset_id"]
    url = f"/api/v1/assistant/analysis/datasets/{dataset}"
    seguridad = f"/api/v1/datasets/{dataset}/security"

    # Sin decidir: vale lo que diga la política.
    assert client.get(f"/api/v1/datasets/{dataset}").json()["llm_allowed"] is True
    assert client.get(seguridad).json()["llm"] == {
        "allowed": None,
        "masked_columns": [],
        "effective": True,
        "default": True,
        "policy": "local",
    }
    llm.reply(completion("## Resumen\nBien."))
    respuesta = client.post(url, json={})
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["sent"]["sample_rows"] == 3
    assert "## Muestra de 3 filas" in llm.last.body["messages"][1]["content"]

    # Quien edita el dataset puede prohibirlo, y volver a dejarlo sin decidir.
    assert (
        client.put(f"{seguridad}/llm", json={"allowed": False}).json()["llm"]["effective"] is False
    )
    assert client.post(url, json={}).status_code == 403
    assert client.put(f"{seguridad}/llm", json={"allowed": None}).json()["llm"]["effective"] is True

    # En modo estricto, lo no decidido no se envía.
    settings.llm.data_policy = LlmDataPolicy.STRICT
    assert client.post(url, json={}).status_code == 403
    assert client.get(f"/api/v1/datasets/{dataset}").json()["llm_allowed"] is False
