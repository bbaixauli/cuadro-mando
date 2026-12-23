"""API de descarga: tokens con ámbito, formatos, filtros en la URL y seguridad de datos."""

# ruff: noqa: F811 (las fixtures importadas se usan como parámetros)

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.db.models import AuditEvent
from tests.integration.api.test_datasets import (  # noqa: F401 (fixtures)
    autor,
    consulta,
    fuente,
)
from tests.integration.api.test_security import (  # noqa: F401 (fixtures)
    Escenario,
    _configurar,
    escenario,
    settings,
)


@pytest.fixture
def api(app: FastAPI) -> Iterator[TestClient]:
    """Cliente sin cookies, como una integración."""
    with TestClient(app) as c:
        yield c


def _token(client: TestClient, scopes: list[str]) -> dict[str, str]:
    respuesta = client.post("/api/v1/tokens", json={"name": "Integración", "scopes": scopes})
    assert respuesta.status_code == 201, respuesta.text
    return {"Authorization": f"Bearer {respuesta.json()['token']}"}


def _csv(texto: str, delimiter: str = ",") -> list[list[str]]:
    return list(csv.reader(io.StringIO(texto.removeprefix("\ufeff")), delimiter=delimiter))


def test_descarga_con_token_y_filtros_en_la_url(
    escenario: Escenario, api: TestClient, migrated_engine: Engine
) -> None:
    e = escenario
    token = _token(e.clients["eva"], ["read"])
    url = f"/api/v1/datasets/{e.dataset}/data"

    # Sin token ni sesión, 401; el token sirve también para listar y consultar.
    assert api.get(url).status_code == 401
    assert [d["id"] for d in api.get("/api/v1/datasets", headers=token).json()] == [e.dataset]
    consulta = api.post(f"/api/v1/datasets/{e.dataset}/query", json={"limit": 1}, headers=token)
    assert consulta.status_code == 200, consulta.text

    respuesta = api.get(
        url,
        params={
            "columns": "id,provincia,importe",
            "filter": ["provincia:in:Valencia|Alicante", "id:le:12"],
            "sort": "-id",
        },
        headers=token,
    )
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.headers["content-type"].startswith("text/csv")
    assert respuesta.headers["x-row-count"] == "8"
    filas = _csv(respuesta.text)
    assert filas[0] == ["id", "provincia", "Importe"]
    assert [int(f[0]) for f in filas[1:]] == [12, 10, 9, 7, 6, 4, 3, 1]

    agrupado = api.get(
        url,
        params={
            "format": "json",
            "group_by": "provincia",
            "aggregate": ["count::filas", "sum:id:suma"],
            "sort": "provincia",
        },
        headers=token,
    )
    assert agrupado.status_code == 200, agrupado.text
    assert [f["provincia"] for f in json.loads(agrupado.content)] == [
        "Alicante",
        "Castellón",
        "Valencia",
    ]

    pagina = api.get(
        url,
        params={
            "columns": "id",
            "sort": "id",
            "limit": 3,
            "offset": 5,
            "csv_delimiter": "semicolon",
        },
        headers=token,
    )
    assert pagina.headers["x-row-count"] == "3"
    assert [f[0] for f in _csv(pagina.text, ";")[1:]] == ["6", "7", "8"]

    excel = api.post(
        url,
        json={
            "format": "xlsx",
            "columns": ["id"],
            "filters": [{"column": "id", "op": "lt", "value": 4}],
        },
        headers=token,
    )
    assert excel.status_code == 200, excel.text
    hoja = load_workbook(io.BytesIO(excel.content)).active
    assert hoja is not None
    assert [c.value for c in hoja["A"]] == ["id", 1, 2, 3]

    with Session(migrated_engine) as db:
        eventos = db.scalars(
            select(AuditEvent).where(AuditEvent.action == "dataset.download")
        ).all()
    assert len(eventos) == 4
    assert all(ev.username == "eva" and ev.detail and "token" in ev.detail for ev in eventos)
    assert {ev.detail["format"] for ev in eventos if ev.detail} == {"csv", "json", "xlsx"}


def test_seguridad_de_datos_y_permisos(escenario: Escenario, api: TestClient) -> None:
    e = escenario
    _configurar(e)
    url = f"/api/v1/datasets/{e.dataset}/data"

    def provincias(usuario: str) -> set[str]:
        respuesta = api.get(
            url,
            params={"format": "json", "columns": "provincia"},
            headers=_token(e.clients[usuario], ["read"]),
        )
        assert respuesta.status_code == 200, respuesta.text
        return {f["provincia"] for f in json.loads(respuesta.content)}

    assert provincias("ana") == {"Valencia"}
    assert provincias("luis") == {"Alicante", "Castellón"}
    assert provincias("marta") == set()

    # Un token solo de carga no lee; sin permiso de descarga, 403; sin acceso, 404.
    carga = _token(e.clients["ana"], ["upload"])
    assert api.get(url, headers=carga).json()["error"]["code"] == "insufficient_scope"
    assert api.get("/api/v1/datasets", headers=carga).status_code == 403
    e.autor.put(
        f"/api/v1/sharing/query/{e.query_id}/roles/{e.roles['Todos']}",
        json={"permissions": ["view"]},
    )
    assert api.get(url, headers=_token(e.clients["ana"], ["read"])).status_code == 403
    e.autor.put(
        f"/api/v1/sharing/query/{e.query_id}/roles/{e.roles['Todos']}", json={"permissions": []}
    )
    assert api.get(url, headers=_token(e.clients["ana"], ["read"])).status_code == 404


def test_consultas_no_validas(escenario: Escenario, api: TestClient) -> None:
    e = escenario
    token = _token(e.clients["eva"], ["read"])
    url = f"/api/v1/datasets/{e.dataset}/data"
    casos: list[dict[str, Any]] = [
        {"filter": "provincia:parecido:x"},
        {"filter": "no_existe:eq:1"},
        {"filter": "id:eq:uno"},
        {"aggregate": "sum:provincia"},
        {"format": "pdf"},
    ]
    for params in casos:
        respuesta = api.get(url, params=params, headers=token)
        assert respuesta.status_code == 422, (params, respuesta.text)
