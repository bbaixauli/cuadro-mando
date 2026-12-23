"""API de carga de tablas: tokens con ámbito, modos, validación por fila, límites y concurrencia."""

# ruff: noqa: F811 (las fixtures importadas se usan como parámetros)

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.config import Settings
from cuadro_mando.db.models import AuditEvent
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_tables import OFICINAS, gestor  # noqa: F401 (fixture)

AddUser = Callable[..., int]
AddRole = Callable[..., int]
NewClient = Callable[[], TestClient]


@pytest.fixture
def settings(settings: Settings) -> Settings:
    tables = settings.tables.model_copy(update={"max_rows": 1000, "import_max_bytes": 16 * 1024})
    return settings.model_copy(update={"tables": tables})


@pytest.fixture
def api(app: FastAPI) -> Iterator[TestClient]:
    """Cliente sin cookies, como una integración."""
    with TestClient(app) as c:
        yield c


def _token(client: TestClient, scopes: list[str]) -> dict[str, str]:
    respuesta = client.post("/api/v1/tokens", json={"name": "Carga", "scopes": scopes})
    assert respuesta.status_code == 201, respuesta.text
    return {"Authorization": f"Bearer {respuesta.json()['token']}"}


@pytest.fixture
def tabla(gestor: TestClient) -> dict[str, Any]:
    respuesta = gestor.post("/api/v1/tables", json=OFICINAS)
    assert respuesta.status_code == 201, respuesta.text
    datos: dict[str, Any] = respuesta.json()
    return datos


def _filas(api: TestClient, token: dict[str, str], tabla: int) -> list[dict[str, Any]]:
    respuesta = api.get(f"/api/v1/tables/{tabla}/rows", params={"limit": 500}, headers=token)
    assert respuesta.status_code == 200, respuesta.text
    return [f["values"] for f in respuesta.json()["items"]]


def test_carga_con_token_en_los_tres_modos(
    gestor: TestClient, tabla: dict[str, Any], api: TestClient, migrated_engine: Engine
) -> None:
    token = _token(gestor, ["upload"])
    url = f"/api/v1/tables/{tabla['id']}/load"

    # Con un token de carga se consulta la definición (para saber qué enviar).
    definicion = api.get(f"/api/v1/tables/{tabla['id']}", headers=token).json()
    assert [c["name"] for c in definicion["columns"]] == ["codigo", "nombre", "provincia", "plazas"]

    alta = api.post(
        url,
        json={
            "rows": [
                {"codigo": "V1", "nombre": "Valencia", "plazas": 10},
                {"codigo": "A1", "nombre": "Alicante", "plazas": "5"},
            ]
        },
        headers=token,
    )
    assert alta.status_code == 200, alta.text
    assert alta.json() == {"inserted": 2, "updated": 0, "deleted": 0}

    upsert = api.post(
        url,
        json={
            "mode": "upsert",
            "rows": [
                {"codigo": "V1", "nombre": "Valencia centro", "plazas": 11},
                {"codigo": "C1", "nombre": "Castellón"},
            ],
        },
        headers=token,
    )
    assert upsert.json() == {"inserted": 1, "updated": 1, "deleted": 0}

    reemplazo = api.post(
        url, json={"mode": "replace", "rows": [{"codigo": "M1", "nombre": "Madrid"}]}, headers=token
    )
    assert reemplazo.json() == {"inserted": 1, "updated": 0, "deleted": 3}
    assert _filas(api, token, tabla["id"]) == [
        {"codigo": "M1", "nombre": "Madrid", "provincia": None, "plazas": None}
    ]

    # El dataset se publica con cada carga.
    datos = api.get(
        f"/api/v1/datasets/{tabla['dataset_id']}/data",
        params={"format": "json"},
        headers=_token(gestor, ["read"]),
    )
    assert json.loads(datos.content) == [
        {"codigo": "M1", "nombre": "Madrid", "provincia": None, "plazas": None}
    ]

    # Fichero JSON por la importación, también con el token.
    fichero = api.post(
        f"/api/v1/tables/{tabla['id']}/import",
        files={"file": ("datos.json", json.dumps({"rows": [{"codigo": "B1", "nombre": "B"}]}))},
        data={"mode": "append"},
        headers=token,
    )
    assert fichero.status_code == 200, fichero.text
    assert fichero.json()["inserted"] == 1

    with Session(migrated_engine) as db:
        eventos = db.scalars(select(AuditEvent).where(AuditEvent.action == "table.import")).all()
    assert [e.detail["mode"] for e in eventos if e.detail] == [
        "append",
        "upsert",
        "replace",
        "append",
    ]
    assert all(e.detail and e.detail["token"].startswith("cm_") for e in eventos)
    assert eventos[-1].detail
    assert eventos[-1].detail["file"] == "datos.json"


def test_carga_no_valida_no_cambia_nada(
    gestor: TestClient, tabla: dict[str, Any], api: TestClient
) -> None:
    token = _token(gestor, ["upload"])
    url = f"/api/v1/tables/{tabla['id']}/load"
    api.post(url, json={"rows": [{"codigo": "V1", "nombre": "Valencia"}]}, headers=token)

    errores = api.post(
        url,
        json={
            "rows": [
                {"codigo": "N1", "nombre": "Nueva"},
                {"codigo": "N2", "plazas": "muchas"},
                {"codigo": "V1", "nombre": "Repetida"},
                {"codigo": "N3", "nombre": "Tres", "otra": 1},
            ]
        },
        headers=token,
    )
    assert errores.status_code == 422
    detalle = errores.json()["error"]["detail"]["errors"]
    assert [e["row"] for e in detalle] == [2, 4, 3]
    assert "nombre: es obligatoria" in detalle[0]["message"]
    assert "columnas desconocidas: otra" in detalle[1]["message"]
    assert detalle[2]["message"] == "ya existe una fila con esa clave"

    no_objeto = api.post(
        url, json={"rows": [{"codigo": "X", "nombre": "x"}, "texto"]}, headers=token
    )
    assert no_objeto.json()["error"]["detail"]["errors"] == [
        {"row": 2, "message": "no es un objeto"}
    ]
    json_malo = api.post(
        f"/api/v1/tables/{tabla['id']}/import",
        files={"file": ("datos.json", b"{no es json")},
        headers=token,
    )
    assert json_malo.status_code == 422
    assert [f["codigo"] for f in _filas(api, token, tabla["id"])] == ["V1"]

    # Límite de tamaño (16 KiB en estas pruebas).
    grande = {"rows": [{"codigo": f"K{i}", "nombre": "x" * 50} for i in range(400)]}
    assert api.post(url, json=grande, headers=token).status_code == 413


def test_ambitos_y_permisos(  # noqa: PLR0917 (fixtures)
    gestor: TestClient,
    tabla: dict[str, Any],
    api: TestClient,
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
) -> None:
    url = f"/api/v1/tables/{tabla['id']}/load"
    fila = {"rows": [{"codigo": "V1", "nombre": "Valencia"}]}
    lectura = _token(gestor, ["read"])
    respuesta = api.post(url, json=fila, headers=lectura)
    assert respuesta.status_code == 403
    assert respuesta.json()["error"]["code"] == "insufficient_scope"

    lectores = add_role("Lectores", users=[add_user("lector")])
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)
    token_lector = _token(lector, ["upload"])
    assert api.post(url, json=fila, headers=token_lector).status_code == 404
    gestor.put(
        f"/api/v1/sharing/table/{tabla['id']}/roles/{lectores}", json={"permissions": ["view"]}
    )
    assert api.get(f"/api/v1/tables/{tabla['id']}", headers=token_lector).status_code == 200
    assert api.post(url, json=fila, headers=token_lector).status_code == 403
    gestor.put(
        f"/api/v1/sharing/table/{tabla['id']}/roles/{lectores}", json={"permissions": ["edit"]}
    )
    assert api.post(url, json=fila, headers=token_lector).status_code == 200


def test_cargas_concurrentes(gestor: TestClient, tabla: dict[str, Any], api: TestClient) -> None:
    token = _token(gestor, ["upload"])
    url = f"/api/v1/tables/{tabla['id']}/load"

    def cargar(lote: int) -> int:
        filas = [{"codigo": f"L{lote}-{i}", "nombre": f"Lote {lote}"} for i in range(20)]
        # Además, todos actualizan la misma fila: sin bloqueo chocarían en la clave.
        filas.append({"codigo": "COMUN", "nombre": f"Lote {lote}"})
        return api.post(url, json={"mode": "upsert", "rows": filas}, headers=token).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        estados = list(pool.map(cargar, range(6)))
    assert estados == [200] * 6

    detalle = api.get(f"/api/v1/tables/{tabla['id']}", headers=token).json()
    assert detalle["row_count"] == 6 * 20 + 1
    datos = api.get(
        f"/api/v1/datasets/{tabla['dataset_id']}/data",
        params={"format": "json", "columns": "codigo"},
        headers=_token(gestor, ["read"]),
    )
    # El último snapshot tiene todas las filas: cada carga publica tras las anteriores.
    assert len(json.loads(datos.content)) == 121
