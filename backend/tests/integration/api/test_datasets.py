"""Snapshots de consultas reales y API de datasets (metadatos, snapshots y consultas DuckDB)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.connections import pool_for, query_limits
from cuadro_mando.datasets.snapshots import materialize
from cuadro_mando.db.models import DatasetSnapshot, SavedQuery, SnapshotStatus
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_connections import _connection
from tests.integration.connectors.test_query import _params, _run
from tests.support.containers import DbParams

AddUser = Callable[..., int]
AddRole = Callable[..., int]

SQL = """
    SELECT id, provincia, importe, fecha
    FROM datasets_src.ventas
    WHERE importe >= :minimo
"""


@pytest.fixture
def fuente(postgres_db: DbParams) -> Iterator[DbParams]:
    params = _params(postgres_db)
    _run(
        params,
        "DROP SCHEMA IF EXISTS datasets_src CASCADE",
        "CREATE SCHEMA datasets_src",
        "CREATE TABLE datasets_src.ventas"
        " (id int8, provincia text, importe numeric(10,2), fecha date)",
        """INSERT INTO datasets_src.ventas
           SELECT g, (ARRAY['Valencia', 'Alicante', 'Castellón'])[1 + g % 3], g * 1.5,
                  DATE '2026-01-01' + g % 30
           FROM generate_series(1, 300) g""",
    )
    yield postgres_db
    _run(params, "DROP SCHEMA datasets_src CASCADE")


@pytest.fixture
def autor(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    usuario = add_user("autor")
    add_role("Autores", ["queries.create", "connections.manage"], users=[usuario])
    login(client, "autor", USER_PASSWORD)
    return client


@pytest.fixture
def consulta(autor: TestClient, fuente: DbParams) -> dict[str, Any]:
    conexion = _connection(autor, fuente)
    respuesta = autor.post(
        "/api/v1/queries",
        json={
            "name": "Ventas",
            "connection_id": conexion["id"],
            "sql": SQL,
            "parameters": [{"name": "minimo", "type": "number", "default": 0}],
            "columns": [{"name": "importe", "label": "Importe", "format": "currency:EUR"}],
        },
    )
    assert respuesta.status_code == 201, respuesta.text
    datos: dict[str, Any] = respuesta.json()
    return datos


def _materialize(
    app: FastAPI, engine: Engine, query_id: int, values: dict[str, Any] | None = None
) -> DatasetSnapshot:
    settings = app.state.settings
    with Session(engine, expire_on_commit=False) as db:
        query = db.get_one(SavedQuery, query_id)
        pool = pool_for(
            app.state.pools, app.state.secret_box, query.connection, settings.connections
        )
        return materialize(
            db,
            app.state.storage,
            pool,
            query,
            values or {},
            limits=query_limits(query.connection, settings.connections),
            settings=settings.datasets,
            trigger="manual",
            triggered_by="pruebas",
        )


def _dataset_id(client: TestClient, query_id: int) -> int:
    datasets = client.get("/api/v1/datasets").json()
    return int(next(d["id"] for d in datasets if d["query_id"] == query_id))


def test_snapshot_y_consultas_sobre_el_dataset(
    app: FastAPI, migrated_engine: Engine, autor: TestClient, consulta: dict[str, Any]
) -> None:
    snapshot = _materialize(app, migrated_engine, consulta["id"], {"minimo": "30"})
    assert snapshot.status == SnapshotStatus.SUCCESS, snapshot.error
    assert snapshot.row_count == 281
    assert snapshot.parameters == {"minimo": "30"}
    assert len(snapshot.sql_hash or "") == 64
    assert snapshot.query_version == 1

    dataset_id = _dataset_id(autor, consulta["id"])
    dataset = autor.get(f"/api/v1/datasets/{dataset_id}").json()
    assert dataset["kind"] == "query"
    assert dataset["current_snapshot"]["row_count"] == 281
    assert dataset["current_snapshot"]["triggered_by"] == "pruebas"
    assert dataset["current_snapshot"]["query_version"] == 1
    assert dataset["columns"][2] == {
        "name": "importe",
        "type": "decimal",
        "source_type": "numeric(10,2)",
        "label": "Importe",
        "format": "currency:EUR",
    }

    agrupado = autor.post(
        f"/api/v1/datasets/{dataset_id}/query",
        json={
            "filters": [{"column": "fecha", "op": "lt", "value": "2026-01-11"}],
            "group_by": ["provincia"],
            "aggregates": [
                {"func": "sum", "column": "importe", "alias": "total"},
                {"func": "count", "alias": "ventas"},
            ],
            "order_by": [{"column": "provincia"}],
            "with_total": True,
        },
    )
    assert agrupado.status_code == 200, agrupado.text
    datos = agrupado.json()
    assert [c["name"] for c in datos["columns"]] == ["provincia", "total", "ventas"]
    assert [r[0] for r in datos["rows"]] == ["Alicante", "Castellón", "Valencia"]
    # Ventas con id 20…300 (importe ≥ 30) y fecha antes del día 11: id % 30 < 10.
    assert sum(r[2] for r in datos["rows"]) == 91
    assert datos["total"] == 3
    assert datos["snapshot_id"] == snapshot.id

    pagina = autor.post(
        f"/api/v1/datasets/{dataset_id}/query",
        json={"columns": ["id"], "order_by": [{"column": "id", "desc": True}], "limit": 3},
    ).json()
    assert pagina["rows"] == [[300], [299], [298]]

    mala = autor.post(f"/api/v1/datasets/{dataset_id}/query", json={"columns": ["no_existe"]})
    assert mala.status_code == 422
    assert mala.json()["error"]["code"] == "invalid_dataset_query"


def test_retencion_y_fallos(
    app: FastAPI,
    migrated_engine: Engine,
    autor: TestClient,
    consulta: dict[str, Any],
    tmp_path: Path,
) -> None:
    ids = [_materialize(app, migrated_engine, consulta["id"]).id for _ in range(4)]
    dataset_id = _dataset_id(autor, consulta["id"])

    # Se conservan los 3 últimos correctos (CM_DATASETS__KEEP_SNAPSHOTS) y sus ficheros.
    snapshots = autor.get(f"/api/v1/datasets/{dataset_id}/snapshots").json()
    assert [s["id"] for s in snapshots] == ids[:0:-1]
    ficheros = sorted(p.name for p in (tmp_path / "datasets").rglob("*.parquet"))
    assert ficheros == sorted(f"{i}.parquet" for i in ids[1:])

    # Un fallo queda registrado y el dataset sigue sirviendo el último correcto.
    with Session(migrated_engine) as db, db.begin():
        db.get_one(SavedQuery, consulta["id"]).sql_text = "SELECT * FROM datasets_src.no_existe"
    fallido = _materialize(app, migrated_engine, consulta["id"])
    assert fallido.status == SnapshotStatus.FAILED
    assert "no_existe" in (fallido.error or "")
    dataset = autor.get(f"/api/v1/datasets/{dataset_id}").json()
    assert dataset["current_snapshot"]["id"] == ids[-1]
    assert autor.get(f"/api/v1/datasets/{dataset_id}/snapshots").json()[0]["status"] == "failed"

    # Al borrar la consulta desaparecen el dataset, sus snapshots y los ficheros.
    assert autor.delete(f"/api/v1/queries/{consulta['id']}").status_code == 204
    assert autor.get(f"/api/v1/datasets/{dataset_id}").status_code == 404
    assert list((tmp_path / "datasets").rglob("*.parquet")) == []
    with Session(migrated_engine) as db:
        assert db.scalars(select(DatasetSnapshot)).all() == []


def test_permisos_del_dataset_son_los_de_la_consulta(  # noqa: PLR0917 (fixtures)
    app: FastAPI,
    migrated_engine: Engine,
    autor: TestClient,
    consulta: dict[str, Any],
    add_user: AddUser,
    add_role: AddRole,
    new_client: Callable[[], TestClient],
) -> None:
    dataset_id = _dataset_id_after(app, migrated_engine, autor, consulta["id"])
    lector_id = add_user("lector")
    lectores = add_role("Lectores", users=[lector_id])
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)

    assert lector.get("/api/v1/datasets").json() == []
    assert lector.get(f"/api/v1/datasets/{dataset_id}").status_code == 404
    assert lector.post(f"/api/v1/datasets/{dataset_id}/query", json={}).status_code == 404

    autor.put(
        f"/api/v1/sharing/query/{consulta['id']}/roles/{lectores}", json={"permissions": ["view"]}
    )
    assert [d["id"] for d in lector.get("/api/v1/datasets").json()] == [dataset_id]
    datos = lector.post(f"/api/v1/datasets/{dataset_id}/query", json={"limit": 1})
    assert datos.status_code == 200
    assert lector.get(f"/api/v1/datasets/{dataset_id}").json()["permissions"] == ["view"]


def _dataset_id_after(app: FastAPI, engine: Engine, client: TestClient, query_id: int) -> int:
    _materialize(app, engine, query_id)
    return _dataset_id(client, query_id)


def test_dataset_sin_datos(
    app: FastAPI, migrated_engine: Engine, autor: TestClient, consulta: dict[str, Any]
) -> None:
    with Session(migrated_engine) as db, db.begin():
        db.get_one(SavedQuery, consulta["id"]).sql_text = "SELECT * FROM datasets_src.no_existe"
    _materialize(app, migrated_engine, consulta["id"])
    dataset_id = _dataset_id(autor, consulta["id"])

    respuesta = autor.post(f"/api/v1/datasets/{dataset_id}/query", json={})
    assert respuesta.status_code == 409
    assert respuesta.json()["error"]["code"] == "no_snapshot"


def test_retencion_abuelo_padre_hijo_por_consulta(
    app: FastAPI,
    migrated_engine: Engine,
    autor: TestClient,
    consulta: dict[str, Any],
    tmp_path: Path,
) -> None:
    url = f"/api/v1/queries/{consulta['id']}"
    assert consulta["retention"] == {
        "custom": False,
        "policy": {"last": 3, "daily": 0, "weekly": 0, "monthly": 0},
        "default": {"last": 3, "daily": 0, "weekly": 0, "monthly": 0},
    }
    # Con muchos «últimos» no se borra nada mientras se preparan los datos.
    cambio = autor.patch(url, json={"retention": {"last": 50}})
    assert cambio.status_code == 200, cambio.text
    assert cambio.json()["retention"]["custom"] is True
    assert cambio.json()["version"] == 1  # la retención no es parte de la definición

    ids = [_materialize(app, migrated_engine, consulta["id"]).id for _ in range(5)]
    # Fechas: dos el 1 de marzo, uno el 2, uno el 3 y el último el 10 (UTC, mediodía).
    fechas = [(1, 9), (1, 12), (2, 12), (3, 12), (10, 12)]
    with Session(migrated_engine) as db, db.begin():
        for snapshot_id, (dia, hora) in zip(ids, fechas, strict=True):
            db.get_one(DatasetSnapshot, snapshot_id).started_at = dt.datetime(
                2026, 3, dia, hora, tzinfo=dt.UTC
            )

    # Se aplica al guardar: el último y el último de cada uno de los 3 días más recientes.
    cambio = autor.patch(url, json={"retention": {"last": 1, "daily": 3}})
    assert cambio.status_code == 200, cambio.text
    runs = autor.get(f"{url}/runs").json()
    assert [(r["id"], r["retention"]) for r in runs] == [
        (ids[4], ["last", "daily"]),
        (ids[3], ["daily"]),
        (ids[2], ["daily"]),
    ]
    ficheros = sorted(p.name for p in (tmp_path / "datasets").rglob("*.parquet"))
    assert ficheros == sorted(f"{i}.parquet" for i in ids[2:])

    dataset_id = _dataset_id(autor, consulta["id"])
    snapshots = autor.get(f"/api/v1/datasets/{dataset_id}/snapshots").json()
    assert snapshots[1]["retention"] == ["daily"]

    # «null» vuelve a la general (los 3 últimos).
    vuelta = autor.patch(url, json={"retention": None})
    assert vuelta.json()["retention"]["custom"] is False
    assert len(autor.get(f"{url}/runs").json()) == 3

    invalida = autor.patch(url, json={"retention": {"last": 0}})
    assert invalida.status_code == 422


def test_consulta_y_descarga_de_snapshots_historicos(
    app: FastAPI, migrated_engine: Engine, autor: TestClient, consulta: dict[str, Any]
) -> None:
    antiguo = _materialize(app, migrated_engine, consulta["id"], {"minimo": "30"})
    actual = _materialize(app, migrated_engine, consulta["id"], {"minimo": "0"})
    dataset_id = _dataset_id(autor, consulta["id"])
    url = f"/api/v1/datasets/{dataset_id}"

    def total(**params: Any) -> Any:
        r = autor.post(f"{url}/query", params=params, json={"with_total": True, "limit": 1})
        return r.json()["total"] if r.status_code == 200 else r.status_code

    assert total() == 300
    assert total(snapshot_id=antiguo.id) == 281
    resultado = autor.post(f"{url}/query", params={"snapshot_id": antiguo.id}, json={})
    assert resultado.json()["snapshot_id"] == antiguo.id
    assert resultado.json()["columns"][2]["label"] == "Importe"

    descarga = autor.get(f"{url}/data", params={"snapshot_id": antiguo.id, "format": "csv"})
    assert descarga.status_code == 200, descarga.text
    assert descarga.headers["x-row-count"] == "281"
    exportacion = autor.post(
        f"{url}/export", params={"snapshot_id": antiguo.id}, json={"format": "json"}
    )
    assert exportacion.status_code == 200, exportacion.text
    assert len(exportacion.json()) == 281
    post = autor.post(f"{url}/data", params={"snapshot_id": actual.id}, json={"format": "json"})
    assert len(post.json()) == 300

    # Un snapshot fallido, inexistente o de otro dataset no se sirve.
    with Session(migrated_engine) as db, db.begin():
        db.get_one(SavedQuery, consulta["id"]).sql_text = "SELECT * FROM datasets_src.no_existe"
    fallido = _materialize(app, migrated_engine, consulta["id"])
    assert fallido.status == SnapshotStatus.FAILED
    assert total(snapshot_id=fallido.id) == 404
    assert total(snapshot_id=999_999) == 404
    error = autor.get(f"{url}/data", params={"snapshot_id": 999_999})
    assert error.status_code == 404
    assert error.json()["error"]["message"] == "El resultado no existe o ya no se conserva"
