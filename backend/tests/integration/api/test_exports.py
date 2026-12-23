"""Descargas de datasets: CSV, JSON y Excel al momento, y exportaciones grandes con un worker."""

# ruff: noqa: F811 (las fixtures importadas se usan como parámetros)

from __future__ import annotations

import csv
import io
import json
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import openpyxl
import pytest
from dramatiq import Worker
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.config import Settings, WorkerSettings
from cuadro_mando.db.models import AuditEvent
from cuadro_mando.jobs.tasks import Jobs
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_datasets import (  # noqa: F401 (fixtures)
    _dataset_id,
    _materialize,
    autor,
    consulta,
    fuente,
)

AddUser = Callable[..., int]
AddRole = Callable[..., int]


@pytest.fixture
def settings(settings: Settings) -> Settings:
    """Por encima de 100 filas la exportación es asíncrona; cola propia por prueba."""
    datasets = settings.datasets.model_copy(update={"export_sync_max_rows": 100})
    worker = WorkerSettings(queue=f"pruebas-{uuid.uuid4().hex[:8]}")
    return settings.model_copy(update={"datasets": datasets, "worker": worker})


@pytest.fixture
def dataset(
    app: FastAPI, migrated_engine: Engine, autor: TestClient, consulta: dict[str, Any]
) -> int:
    _materialize(app, migrated_engine, consulta["id"])
    return _dataset_id(autor, consulta["id"])


@pytest.fixture
def worker(settings: Settings) -> Iterator[Worker]:
    jobs = Jobs(settings)
    w = Worker(jobs.broker, queues={settings.worker.queue}, worker_threads=1, worker_timeout=100)
    w.start()
    yield w
    w.stop(timeout=10_000)
    jobs.close()


FILTRO = {
    "filters": [{"column": "importe", "op": "ge", "value": 400}],
    "order_by": [{"column": "id"}],
}


def _audit(engine: Engine, action: str) -> list[AuditEvent]:
    with Session(engine) as db:
        return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action)))


def test_csv_al_momento_con_filtros_y_etiquetas(
    autor: TestClient,
    dataset: int,
    migrated_engine: Engine,
) -> None:
    respuesta = autor.post(
        f"/api/v1/datasets/{dataset}/export", json={"format": "csv", "csv_delimiter": ";", **FILTRO}
    )

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.headers["content-type"].startswith("text/csv")
    assert respuesta.headers["x-row-count"] == "34"
    assert respuesta.headers["content-disposition"].startswith('attachment; filename="ventas-')
    filas = list(csv.reader(io.StringIO(respuesta.content.decode("utf-8-sig")), delimiter=";"))
    assert filas[0] == ["id", "provincia", "Importe", "fecha"]
    assert len(filas) == 35
    assert filas[1][0] == "267"
    assert filas[1][2] == "400.50"
    evento = _audit(migrated_engine, "dataset.download")[0]
    assert (evento.username, evento.detail) == (
        "autor",
        {"format": "csv", "rows": 34, "snapshot": evento.detail["snapshot"]},  # type: ignore[index]
    )


def test_json_y_excel_con_tipos_y_formatos(autor: TestClient, dataset: int) -> None:
    datos = autor.post(f"/api/v1/datasets/{dataset}/export", json={"format": "json", **FILTRO})
    assert datos.headers["content-type"] == "application/json"
    filas = json.loads(datos.content)
    assert len(filas) == 34
    assert filas[0] == {
        "id": 267,
        "provincia": "Valencia",
        "importe": "400.50",
        "fecha": "2026-01-28",
    }

    agrupado = autor.post(
        f"/api/v1/datasets/{dataset}/export",
        json={
            "format": "xlsx",
            "group_by": ["provincia"],
            "aggregates": [{"func": "sum", "column": "importe", "alias": "total"}],
            "order_by": [{"column": "provincia"}],
        },
    )
    assert agrupado.status_code == 200, agrupado.text
    hoja = openpyxl.load_workbook(io.BytesIO(agrupado.content)).active
    assert hoja is not None
    assert [c.value for c in hoja[1]] == ["provincia", "total"]
    assert hoja.max_row == 4
    assert hoja["B2"].value == sum(g * 1.5 for g in range(1, 301) if g % 3 == 1)  # Alicante

    libro = autor.post(f"/api/v1/datasets/{dataset}/export", json={"format": "xlsx", **FILTRO})
    hoja = openpyxl.load_workbook(io.BytesIO(libro.content)).active
    assert hoja is not None
    assert hoja["C1"].value == "Importe"
    assert hoja["C2"].value == 400.5
    assert hoja["C2"].number_format == "#,##0.00 [$€-es-ES]"
    assert hoja["D2"].number_format == "dd/mm/yyyy"


def test_exportacion_grande_asincrona(  # noqa: PLR0917
    autor: TestClient,
    dataset: int,
    worker: Worker,
    migrated_engine: Engine,
    add_user: AddUser,
    new_client: Callable[[], TestClient],
) -> None:
    pedida = autor.post(f"/api/v1/datasets/{dataset}/export", json={"format": "csv"})
    assert pedida.status_code == 202, pedida.text
    exportacion = pedida.json()
    assert (exportacion["status"], exportacion["dataset_name"]) == ("queued", "Ventas")

    deadline = time.monotonic() + 30
    while (estado := autor.get(f"/api/v1/exports/{exportacion['id']}").json())["status"] in {
        "queued",
        "running",
    }:
        assert time.monotonic() < deadline
        time.sleep(0.3)
    assert estado["status"] == "success", estado
    assert estado["row_count"] == 300
    assert [e["id"] for e in autor.get("/api/v1/exports").json()] == [exportacion["id"]]

    fichero = autor.get(f"/api/v1/exports/{exportacion['id']}/file")
    assert fichero.status_code == 200
    assert len(fichero.content.decode("utf-8-sig").splitlines()) == 301
    assert [e.action for e in _audit(migrated_engine, "dataset.export")] == ["dataset.export"]
    assert len(_audit(migrated_engine, "dataset.download")) == 1

    # Las exportaciones son de quien las pide.
    add_user("otro")
    otro = new_client()
    login(otro, "otro", USER_PASSWORD)
    assert otro.get(f"/api/v1/exports/{exportacion['id']}").status_code == 404
    assert otro.get("/api/v1/exports").json() == []

    assert autor.delete(f"/api/v1/exports/{exportacion['id']}").status_code == 204
    assert autor.get("/api/v1/exports").json() == []


def test_permisos_y_errores(  # noqa: PLR0917
    app: FastAPI,
    migrated_engine: Engine,
    autor: TestClient,
    consulta: dict[str, Any],
    add_user: AddUser,
    add_role: AddRole,
    new_client: Callable[[], TestClient],
) -> None:
    qid = consulta["id"]
    sin_snapshot = autor.post(f"/api/v1/queries/{qid}/run")  # crea el dataset (en cola)
    assert sin_snapshot.status_code == 202
    ds = _dataset_id(autor, qid)
    assert autor.post(f"/api/v1/datasets/{ds}/export", json={"format": "csv"}).status_code == 409

    _materialize(app, migrated_engine, qid)
    mala = autor.post(
        f"/api/v1/datasets/{ds}/export",
        json={"format": "csv", "filters": [{"column": "nope", "op": "eq", "value": 1}]},
    )
    assert mala.status_code == 422
    assert mala.json()["error"]["code"] == "invalid_dataset_query"

    lector_id = add_user("lector")
    lectores = add_role("Lectores", users=[lector_id])
    autor.put(f"/api/v1/sharing/query/{qid}/roles/{lectores}", json={"permissions": ["view"]})
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)
    assert lector.post(f"/api/v1/datasets/{ds}/export", json={"format": "csv"}).status_code == 403
    autor.put(f"/api/v1/sharing/query/{qid}/roles/{lectores}", json={"permissions": ["download"]})
    assert (
        lector.post(f"/api/v1/datasets/{ds}/export", json={"format": "json", **FILTRO}).status_code
        == 200
    )
