"""Destinos de los envíos y entrega en una carpeta de red (#100, fase 2), contra Samba."""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Callable
from typing import Any

import pytest
import smbclient
from dramatiq import Worker
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from cuadro_mando.config import Settings, WorkerSettings
from cuadro_mando.db.models import SnapshotStatus
from cuadro_mando.jobs.tasks import Jobs
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_envios import _audit, _fire, _plan, _runs, _terminadas
from tests.integration.api.test_jobs import _finished, _query, _wait
from tests.support.containers import DbParams, SmbParams

AddUser = Callable[..., int]
AddRole = Callable[..., int]


@pytest.fixture
def settings(settings: Settings) -> Settings:
    worker_settings = WorkerSettings(
        queue=f"pruebas-{uuid.uuid4().hex[:8]}",
        min_backoff_seconds=1,
        max_backoff_seconds=1,
        busy_retry_seconds=1,
        max_retries=1,
        threads=2,
    )
    return settings.model_copy(update={"worker": worker_settings})


@pytest.fixture
def programador(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    usuario = add_user("programador")
    add_role(
        "Programadores",
        ["queries.create", "connections.manage", "deliveries.manage"],
        users=[usuario],
    )
    login(client, "programador", USER_PASSWORD)
    return client


def _credencial(client: TestClient, smb: SmbParams, password: str | None = None) -> int:
    respuesta = client.post(
        "/api/v1/db-credentials",
        json={
            "name": f"Samba {uuid.uuid4().hex[:6]}",
            "username": smb.username,
            "password": password or smb.password,
        },
    )
    assert respuesta.status_code == 201, respuesta.text
    return int(respuesta.json()["id"])


def _destino(
    client: TestClient, smb: SmbParams, credential_id: int, **extra: Any
) -> dict[str, Any]:
    body = {
        "name": f"Carpeta {uuid.uuid4().hex[:6]}",
        "kind": "smb",
        "address": smb.address,
        "credential_id": credential_id,
        "options": {"port": smb.port},
    } | extra
    respuesta = client.post("/api/v1/delivery-targets", json=body)
    assert respuesta.status_code == 201, respuesta.text
    datos: dict[str, Any] = respuesta.json()
    return datos


def _leer(smb: SmbParams, *ruta: str) -> bytes:
    cache: dict[str, Any] = {}
    try:
        smbclient.register_session(
            smb.host, smb.username, smb.password, port=smb.port, connection_cache=cache
        )
        with smbclient.open_file(
            "\\".join((smb.address, *ruta)), mode="rb", port=smb.port, connection_cache=cache
        ) as f:
            datos: bytes = f.read()
        return datos
    finally:
        smbclient.reset_connection_cache(connection_cache=cache)


def _listar(smb: SmbParams, *ruta: str) -> list[str]:
    cache: dict[str, Any] = {}
    try:
        smbclient.register_session(
            smb.host, smb.username, smb.password, port=smb.port, connection_cache=cache
        )
        nombres: list[str] = smbclient.listdir(
            "\\".join((smb.address, *ruta)), port=smb.port, connection_cache=cache
        )
        return nombres
    finally:
        smbclient.reset_connection_cache(connection_cache=cache)


def test_destinos_crud_y_probar(
    programador: TestClient, smb_server: SmbParams, migrated_engine: Engine
) -> None:
    credencial = _credencial(programador, smb_server)
    mala = programador.post(
        "/api/v1/delivery-targets",
        json={"name": "Mal", "kind": "smb", "address": "nas/datos", "credential_id": credencial},
    )
    assert mala.status_code == 422
    assert mala.json()["error"]["code"] == "invalid_target"
    no_disponible = programador.post(
        "/api/v1/delivery-targets",
        json={"name": "FTP", "kind": "ftp", "address": "x", "credential_id": credencial},
    )
    assert no_disponible.status_code == 422

    destino = _destino(programador, smb_server, credencial, address=f"{smb_server.address}\\\\")
    assert destino["address"] == smb_server.address
    assert destino["options"] == {"port": smb_server.port, "encrypt": False}
    assert destino["credential"]["id"] == credencial
    repetido = programador.post(
        "/api/v1/delivery-targets",
        json={
            "name": destino["name"].upper(),
            "kind": "smb",
            "address": smb_server.address,
            "credential_id": credencial,
        },
    )
    assert repetido.status_code == 409

    prueba = programador.post(f"/api/v1/delivery-targets/{destino['id']}/test").json()
    assert prueba["ok"] is True, prueba
    assert [s["key"] for s in prueba["steps"]] == ["dns", "tcp", "session", "write"]
    assert _listar(smb_server) == []  # el fichero de prueba se borra

    # Sin guardar, con una credencial que no vale y con un recurso que no existe.
    erronea = _credencial(programador, smb_server, password="otra")
    sin_guardar = {
        "kind": "smb",
        "address": smb_server.address,
        "options": {"port": smb_server.port},
    }
    fallo = programador.post(
        "/api/v1/delivery-targets/test", json=sin_guardar | {"credential_id": erronea}
    ).json()
    assert fallo["ok"] is False
    paso = next(s for s in fallo["steps"] if s["status"] == "failed")
    assert (paso["key"], paso["code"]) == ("session", "SMB-auth")
    sin_recurso = programador.post(
        "/api/v1/delivery-targets/test",
        json=sin_guardar
        | {"credential_id": credencial, "address": f"\\\\{smb_server.host}\\noexiste"},
    ).json()
    paso = next(s for s in sin_recurso["steps"] if s["status"] == "failed")
    assert paso["key"] in {"session", "write"}

    # Las credenciales cuentan los destinos que las usan y no se borran si están en uso.
    lista = programador.get("/api/v1/db-credentials").json()
    assert next(c for c in lista if c["id"] == credencial)["target_count"] == 1
    assert programador.delete(f"/api/v1/db-credentials/{credencial}").status_code == 409

    cambio = programador.put(
        f"/api/v1/delivery-targets/{destino['id']}",
        json={
            "name": destino["name"],
            "kind": "smb",
            "address": smb_server.address,
            "credential_id": credencial,
            "options": {"port": smb_server.port},
            "is_active": False,
        },
    )
    assert cambio.status_code == 200, cambio.text
    disponibles = programador.get("/api/v1/delivery-targets/available").json()
    assert destino["id"] not in [d["id"] for d in disponibles]

    assert programador.delete(f"/api/v1/delivery-targets/{destino['id']}").status_code == 204
    acciones = [e.action for e in _audit(migrated_engine, "delivery_target.test")]
    assert acciones == ["delivery_target.test"]


def test_destinos_solo_con_gestionar_conexiones(
    client: TestClient, add_user: AddUser, add_role: AddRole
) -> None:
    usuario = add_user("envios")
    add_role("Envíos", ["queries.create", "deliveries.manage"], users=[usuario])
    login(client, "envios", USER_PASSWORD)
    assert client.get("/api/v1/delivery-targets").status_code == 403
    assert client.get("/api/v1/delivery-targets/available").status_code == 200
    assert (
        client.post(
            "/api/v1/delivery-targets",
            json={"name": "X", "kind": "smb", "address": r"\\a\b", "credential_id": 1},
        ).status_code
        == 403
    )


def test_envio_a_carpeta_de_red_tras_la_ejecucion_planificada(  # noqa: PLR0917
    programador: TestClient,
    fuente: DbParams,
    smb_server: SmbParams,
    jobs: Jobs,
    worker: Worker,
    migrated_engine: Engine,
) -> None:
    destino = _destino(programador, smb_server, _credencial(programador, smb_server))
    consulta = _query(programador, fuente)
    qid = consulta["id"]
    _plan(programador, qid, hasta=4)

    sin_destino = programador.post(
        f"/api/v1/queries/{qid}/deliveries",
        json={"name": "Sin destino", "kind": "smb", "export_format": "csv"},
    )
    assert sin_destino.status_code == 422
    mala_carpeta = programador.post(
        f"/api/v1/queries/{qid}/deliveries",
        json={
            "name": "Mala",
            "kind": "smb",
            "target_id": destino["id"],
            "export_format": "csv",
            "options": {"folder": "x/{param.otro}"},
        },
    )
    assert mala_carpeta.status_code == 422
    assert any("Subcarpeta" in p for p in mala_carpeta.json()["error"]["detail"])

    carpeta = f"pruebas-{uuid.uuid4().hex[:6]}"
    respuesta = programador.post(
        f"/api/v1/queries/{qid}/deliveries",
        json={
            "name": "A la carpeta",
            "kind": "smb",
            "target_id": destino["id"],
            "export_format": "csv",
            "file_name": "numeros-{param.hasta}",
            "options": {"folder": f"{carpeta}/hasta-{{param.hasta}}", "csv_delimiter": ";"},
        },
    )
    assert respuesta.status_code == 201, respuesta.text
    assert respuesta.json()["target"]["id"] == destino["id"]

    # Un destino en uso no se borra.
    assert programador.delete(f"/api/v1/delivery-targets/{destino['id']}").status_code == 409

    _fire(jobs, qid)
    snapshots = _wait(migrated_engine, qid, _finished)
    assert snapshots[0].status == SnapshotStatus.SUCCESS, snapshots[0].error
    run = _runs(programador, qid, _terminadas)[0]
    assert run["status"] == "success", run["error"]
    assert run["file_name"] == "numeros-4.csv"
    assert run["detail"]["path"] == f"{smb_server.address}\\{carpeta}\\hasta-4\\numeros-4.csv"
    assert run["detail"]["target"] == destino["name"]

    assert _listar(smb_server, carpeta, "hasta-4") == ["numeros-4.csv"]  # sin el .part
    contenido = _leer(smb_server, carpeta, "hasta-4", "numeros-4.csv").decode("utf-8-sig")
    assert len(list(csv.reader(io.StringIO(contenido), delimiter=";"))) == 5

    # Otra entrega con el mismo nombre sustituye al fichero.
    _fire(jobs, qid)
    _wait(migrated_engine, qid, lambda s: _finished(s, 2))
    runs = _runs(programador, qid, lambda r: _terminadas(r, 2))
    assert runs[0]["status"] == "success", runs[0]["error"]
    assert _listar(smb_server, carpeta, "hasta-4") == ["numeros-4.csv"]

    evento = _audit(migrated_engine, "delivery.send")[-1]
    assert evento.detail is not None
    assert evento.detail["kind"] == "smb"
    assert evento.detail["path"].endswith("numeros-4.csv")


def test_envio_a_carpeta_con_credencial_erronea_falla(  # noqa: PLR0917
    programador: TestClient,
    fuente: DbParams,
    smb_server: SmbParams,
    jobs: Jobs,
    worker: Worker,
    migrated_engine: Engine,
) -> None:
    erronea = _credencial(programador, smb_server, password="otra")
    destino = _destino(programador, smb_server, erronea)
    qid = _query(programador, fuente)["id"]
    _plan(programador, qid)
    respuesta = programador.post(
        f"/api/v1/queries/{qid}/deliveries",
        json={
            "name": "Carpeta",
            "kind": "smb",
            "target_id": destino["id"],
            "export_format": "json",
        },
    )
    assert respuesta.status_code == 201, respuesta.text
    _fire(jobs, qid)
    _wait(migrated_engine, qid, _finished)
    run = _runs(programador, qid, _terminadas)[0]
    assert run["status"] == "failed"
    assert run["attempt"] == 1  # un error de credenciales no se reintenta
    assert "usuario o la contraseña" in run["error"]
