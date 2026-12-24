"""Datasets combinados: cruce de datasets con la seguridad de cada componente."""

# ruff: noqa: F811 (las fixtures importadas se usan como parámetros)

from __future__ import annotations

import csv
import io
import time
from collections.abc import Callable
from typing import Any

import pytest
from dramatiq import Worker
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.db.models import AuditEvent
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_connections import _connection
from tests.integration.api.test_datasets import (  # noqa: F401 (fixtures)
    _dataset_id,
    _materialize,
    autor,
    consulta,
    fuente,
)
from tests.integration.api.test_security import settings, worker  # noqa: F401 (fixtures)
from tests.integration.connectors.test_query import _params, _run
from tests.support.containers import DbParams

AddUser = Callable[..., int]
AddRole = Callable[..., int]
NewClient = Callable[[], TestClient]


class Escenario:
    def __init__(self, autor: TestClient, ventas: int, provincias: int, ids: dict[str, int]):
        self.autor = autor
        self.ventas = ventas
        self.provincias = provincias
        self.query_ids = ids
        self.roles: dict[str, int] = {}
        self.clients: dict[str, TestClient] = {}

    def definicion(self, join: str = "left") -> dict[str, Any]:
        return {
            "sources": [
                {"alias": "v", "dataset_id": self.ventas},
                {
                    "alias": "p",
                    "dataset_id": self.provincias,
                    "join": join,
                    "on": [{"source": "v", "column": "provincia", "other_column": "nombre"}],
                },
            ],
            "columns": [
                {"source": "v", "column": "id", "name": "id"},
                {"source": "v", "column": "provincia", "name": "provincia"},
                {"source": "v", "column": "importe", "name": "importe"},
                {"source": "v", "column": "fecha", "name": "fecha"},
                {"source": "p", "column": "comunidad", "name": "comunidad"},
            ],
        }

    def crear(self, join: str = "left", nombre: str = "Ventas por comunidad") -> dict[str, Any]:
        respuesta = self.autor.post(
            "/api/v1/datasets",
            json={"name": nombre, "description": "Cruce", "definition": self.definicion(join)},
        )
        assert respuesta.status_code == 201, respuesta.text
        datos: dict[str, Any] = respuesta.json()
        # Se comparte como cualquier objeto; leerlo exige además permiso en cada componente.
        for rol in ("Lectores", "Solo ventas"):
            compartido = self.autor.put(
                f"/api/v1/sharing/dataset/{datos['id']}/roles/{self.roles[rol]}",
                json={"permissions": ["view", "download"]},
            )
            assert compartido.status_code == 200, compartido.text
        return datos


@pytest.fixture
def escenario(  # noqa: PLR0917 (fixtures)
    app: FastAPI,
    migrated_engine: Engine,
    autor: TestClient,
    consulta: dict[str, Any],
    fuente: DbParams,
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
) -> Escenario:
    # Castellón no está en la tabla de provincias: el cruce interno pierde sus 100 ventas.
    _run(
        _params(fuente),
        "CREATE TABLE datasets_src.provincias (nombre text, comunidad text)",
        "INSERT INTO datasets_src.provincias VALUES"
        " ('Valencia', 'Comunitat Valenciana'), ('Alicante', 'Comunitat Valenciana'),"
        " ('Madrid', 'Comunidad de Madrid')",
    )
    conexion = autor.get("/api/v1/connections").json()
    conexion_id = conexion[0]["id"] if conexion else _connection(autor, fuente)["id"]
    creada = autor.post(
        "/api/v1/queries",
        json={
            "name": "Provincias",
            "connection_id": conexion_id,
            "sql": "SELECT nombre, comunidad FROM datasets_src.provincias",
        },
    )
    assert creada.status_code == 201, creada.text
    provincias = creada.json()["id"]
    for query_id in (consulta["id"], provincias):
        _materialize(app, migrated_engine, query_id)
    e = Escenario(
        autor,
        _dataset_id(autor, consulta["id"]),
        _dataset_id(autor, provincias),
        {"ventas": consulta["id"], "provincias": provincias},
    )
    usuarios = {"ana": ["Valencia", "Lectores"], "luis": ["Lectores"], "eva": ["Solo ventas"]}
    ids = {u: add_user(u) for u in usuarios}
    for rol in ["Valencia", "Lectores", "Solo ventas"]:
        e.roles[rol] = add_role(rol, users=[ids[u] for u, rs in usuarios.items() if rol in rs])
    for query_id in e.query_ids.values():
        autor.put(
            f"/api/v1/sharing/query/{query_id}/roles/{e.roles['Lectores']}",
            json={"permissions": ["view", "download"]},
        )
    autor.put(
        f"/api/v1/sharing/query/{consulta['id']}/roles/{e.roles['Solo ventas']}",
        json={"permissions": ["view", "download"]},
    )
    for u in usuarios:
        c = new_client()
        login(c, u, USER_PASSWORD)
        e.clients[u] = c
    return e


def _por(client: TestClient, dataset: int, columna: str) -> dict[str | None, int]:
    respuesta = client.post(
        f"/api/v1/datasets/{dataset}/query",
        json={"group_by": [columna], "aggregates": [{"func": "count", "alias": "n"}]},
    )
    assert respuesta.status_code == 200, respuesta.text
    return {fila[0]: fila[1] for fila in respuesta.json()["rows"]}


def test_crear_consultar_modificar_y_borrar(escenario: Escenario, migrated_engine: Engine) -> None:
    e = escenario
    vista = e.autor.post(
        "/api/v1/datasets/preview", json={"definition": e.definicion("inner"), "limit": 5}
    )
    assert vista.status_code == 200, vista.text
    assert len(vista.json()["rows"]) == 5
    assert [c["name"] for c in vista.json()["columns"]] == [
        "id",
        "provincia",
        "importe",
        "fecha",
        "comunidad",
    ]

    combinado = e.crear()
    assert combinado["kind"] == "combined"
    assert combinado["description"] == "Cruce"
    assert combinado["definition"]["sources"][1]["join"] == "left"
    assert combinado["data_at"] is not None
    assert combinado["llm_allowed"] is False
    columnas = {c["name"]: c for c in combinado["columns"]}
    # Los metadatos (etiqueta y formato) vienen de la consulta del componente.
    assert columnas["importe"]["label"] == "Importe"
    assert columnas["importe"]["format"] == "currency:EUR"

    url = f"/api/v1/datasets/{combinado['id']}"
    assert any(d["id"] == combinado["id"] for d in e.autor.get("/api/v1/datasets").json())
    assert e.autor.get(url).json()["name"] == "Ventas por comunidad"
    assert _por(e.autor, combinado["id"], "comunidad") == {"Comunitat Valenciana": 200, None: 100}
    filtrada = e.autor.post(
        f"{url}/query",
        json={
            "filters": [{"column": "comunidad", "op": "eq", "value": "Comunitat Valenciana"}],
            "with_total": True,
        },
    )
    assert filtrada.json()["total"] == 200
    assert filtrada.json()["snapshot_id"] is None

    cambiada = e.autor.put(
        url, json={"name": "Solo con comunidad", "definition": e.definicion("inner")}
    )
    assert cambiada.status_code == 200, cambiada.text
    assert cambiada.json()["name"] == "Solo con comunidad"
    assert _por(e.autor, combinado["id"], "comunidad") == {"Comunitat Valenciana": 200}

    assert e.autor.delete(url).status_code == 204
    assert e.autor.get(url).status_code == 404
    with Session(migrated_engine) as db:
        acciones = db.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.action.like("dataset.%"))
            .order_by(AuditEvent.id)
        ).all()
    assert acciones == ["dataset.create", "dataset.update", "dataset.delete"]


def test_definiciones_no_validas(escenario: Escenario) -> None:
    e = escenario
    definicion = e.definicion()
    definicion["columns"].append({"source": "p", "column": "no_existe", "name": "x"})
    mala = e.autor.post("/api/v1/datasets", json={"name": "Mal", "definition": definicion})
    assert mala.status_code == 422
    definicion = e.definicion()
    definicion["sources"][1]["dataset_id"] = 999_999
    assert (
        e.autor.post("/api/v1/datasets", json={"name": "X", "definition": definicion}).status_code
        == 409
    )
    # Un dataset combinado no se cruza con otro ni se modifica el de una consulta.
    combinado = e.crear()
    definicion = e.definicion()
    definicion["sources"][1]["dataset_id"] = combinado["id"]
    assert (
        e.autor.post("/api/v1/datasets", json={"name": "X", "definition": definicion}).status_code
        == 422
    )
    assert (
        e.autor.put(
            f"/api/v1/datasets/{e.ventas}", json={"name": "X", "definition": e.definicion()}
        ).status_code
        == 403
    )
    assert e.autor.delete(f"/api/v1/datasets/{e.ventas}").status_code == 403


def test_permisos_y_seguridad_de_cada_componente(escenario: Escenario) -> None:
    e = escenario
    combinado = e.crear()
    url = f"/api/v1/datasets/{combinado['id']}"
    ana, luis, eva = e.clients["ana"], e.clients["luis"], e.clients["eva"]

    # Leer un combinado exige permiso sobre todos los datasets que cruza.
    assert luis.get(url).status_code == 200
    denegada = eva.post(f"{url}/query", json={})
    assert denegada.status_code == 403
    assert "Provincias" in denegada.json()["error"]["message"]
    assert (
        eva.post("/api/v1/datasets", json={"name": "X", "definition": e.definicion()}).status_code
        == 403
    )
    assert all(d["id"] != combinado["id"] for d in eva.get("/api/v1/datasets").json())

    # La seguridad de fila de un componente se aplica antes del cruce.
    seguridad = e.autor.put(
        f"/api/v1/datasets/{e.ventas}/security",
        json={
            "row_security": True,
            "exempt_role_ids": [],
            "rules": [
                {
                    "role_id": e.roles["Valencia"],
                    "column": "provincia",
                    "source": "fixed",
                    "values": ["Valencia"],
                }
            ],
        },
    )
    assert seguridad.status_code == 200, seguridad.text
    assert _por(ana, combinado["id"], "provincia") == {"Valencia": 100}
    assert _por(luis, combinado["id"], "provincia") == {}  # sin regla: nada
    assert _por(e.autor, combinado["id"], "provincia") == {
        "Valencia": 100,
        "Alicante": 100,
        "Castellón": 100,
    }

    # Si un componente exige agregar, el combinado también, solo por sus columnas permitidas.
    agregacion = e.autor.put(
        f"/api/v1/datasets/{e.provincias}/security",
        json={
            "row_security": False,
            "aggregation_rules": [{"role_id": None, "group_by": ["comunidad"]}],
        },
    )
    assert agregacion.status_code == 200, agregacion.text
    detalle = ana.post(f"{url}/query", json={})
    assert detalle.status_code == 403
    assert detalle.json()["error"]["code"] == "data_policy"
    assert ana.post(f"{url}/query", json={"group_by": ["provincia"]}).status_code == 403
    assert _por(ana, combinado["id"], "comunidad") == {"Comunitat Valenciana": 100}
    assert ana.get(url).json()["policy"]["aggregation_required"] is True


def test_borrar_lo_que_usa_un_combinado_y_snapshots(escenario: Escenario) -> None:
    e = escenario
    combinado = e.crear()
    borrar = e.autor.delete(f"/api/v1/queries/{e.query_ids['provincias']}")
    assert borrar.status_code == 409
    assert borrar.json()["error"]["code"] == "in_use"
    historico = e.autor.post(f"/api/v1/datasets/{combinado['id']}/query?snapshot_id=1", json={})
    assert historico.status_code == 422
    assert historico.json()["error"]["code"] == "combined_snapshot"
    e.autor.delete(f"/api/v1/datasets/{combinado['id']}")
    assert e.autor.delete(f"/api/v1/queries/{e.query_ids['provincias']}").status_code == 204


def test_descargas_al_momento_y_asincronas(escenario: Escenario, worker: Worker) -> None:
    e = escenario
    combinado = e.crear("inner")
    url = f"/api/v1/datasets/{combinado['id']}"
    luis = e.clients["luis"]

    # 200 filas con el cruce interno (> 150): asíncrona, con la definición guardada.
    pedida = luis.post(f"{url}/export", json={"format": "json"})
    assert pedida.status_code == 202, pedida.text
    deadline = time.monotonic() + 30
    while luis.get(f"/api/v1/exports/{pedida.json()['id']}").json()["status"] != "success":
        assert time.monotonic() < deadline
        time.sleep(0.3)
    datos = luis.get(f"/api/v1/exports/{pedida.json()['id']}/file").json()
    assert len(datos) == 200
    assert {d["comunidad"] for d in datos} == {"Comunitat Valenciana"}

    al_momento = luis.post(
        f"{url}/export",
        json={
            "format": "csv",
            "filters": [{"column": "provincia", "op": "eq", "value": "Alicante"}],
        },
    )
    assert al_momento.status_code == 200, al_momento.text
    filas = list(csv.reader(io.StringIO(al_momento.content.decode("utf-8-sig"))))
    assert filas[0] == ["id", "provincia", "Importe", "fecha", "comunidad"]
    assert len(filas) == 101
    assert e.clients["eva"].post(f"{url}/export", json={"format": "csv"}).status_code == 403


def test_componente_de_cuadro_de_mando(
    escenario: Escenario, add_user: AddUser, add_role: AddRole, new_client: NewClient
) -> None:
    e = escenario
    combinado = e.crear()
    rol = add_role("Diseño", ["dashboards.create"], users=[add_user("disenadora")])
    for tipo, objeto in [
        *(("query", q) for q in e.query_ids.values()),
        ("dataset", combinado["id"]),
    ]:
        e.autor.put(f"/api/v1/sharing/{tipo}/{objeto}/roles/{rol}", json={"permissions": ["view"]})
    disenadora = new_client()
    login(disenadora, "disenadora", USER_PASSWORD)
    creado = disenadora.post(
        "/api/v1/dashboards",
        json={
            "name": "Comunidades",
            "spec": {
                "components": [
                    {
                        "id": "por-comunidad",
                        "type": "bar",
                        "title": "Por comunidad",
                        "position": {"x": 0, "y": 0, "w": 6, "h": 4},
                        "data": {
                            "dataset_id": combinado["id"],
                            "dimensions": ["comunidad"],
                            "measures": [{"func": "count", "label": "Ventas"}],
                        },
                    }
                ],
                "filters": [
                    {
                        "id": "provincias",
                        "label": "Provincias",
                        "type": "values",
                        "targets": [{"component_id": "por-comunidad", "column": "provincia"}],
                        "source": {"dataset_id": combinado["id"], "column": "provincia"},
                    }
                ],
            },
        },
    )
    assert creado.status_code == 201, creado.text
    cuadro = creado.json()["id"]
    datos = disenadora.post(f"/api/v1/dashboards/{cuadro}/components/por-comunidad/data", json={})
    assert datos.status_code == 200, datos.text
    filas = {f[0]: f[1] for f in datos.json()["rows"]}
    assert filas == {"Comunitat Valenciana": 200, None: 100}
    valores = disenadora.get(f"/api/v1/dashboards/{cuadro}/filters/provincias/values")
    assert valores.status_code == 200, valores.text
    assert {o["value"] for o in valores.json()["options"]} == {"Valencia", "Alicante", "Castellón"}
