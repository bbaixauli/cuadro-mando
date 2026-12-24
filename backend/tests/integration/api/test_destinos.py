"""Destinos de los envíos y entrega en una carpeta de red (#100, fase 2), contra Samba."""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
import smbclient
from dramatiq import Worker
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from cuadro_mando.config import Settings, WorkerSettings
from cuadro_mando.db.models import DbCredential, SnapshotStatus
from cuadro_mando.jobs.tasks import Jobs
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_envios import _audit, _fire, _plan, _runs, _terminadas
from tests.integration.api.test_jobs import _finished, _query, _wait
from tests.support.containers import DbParams, SftpParams, SmbParams
from tests.support.ftp import PASSWORD as FTP_PASSWORD
from tests.support.ftp import USERNAME as FTP_USER
from tests.support.ftp import FakeFtp
from tests.support.receiver import Receiver, receiver
from tests.support.tls import create_server_cert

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


# --- Credenciales con clave SSH, FTP(S) y SFTP -------------------------------------------------


@pytest.fixture
def ftps(tmp_path: Path) -> Iterator[tuple[FakeFtp, str]]:
    """Servidor FTPS en proceso y la CA de su certificado."""
    certs = create_server_cert(tmp_path / "certs", ["localhost"])
    with FakeFtp(tmp_path / "ftp", certs) as servidor:
        (servidor.root / "entrada").mkdir()
        yield servidor, certs.ca_file.read_text()


def _clave_ssh(client: TestClient, sftp: SftpParams, **extra: Any) -> httpx2.Response:
    return client.post(
        "/api/v1/db-credentials",
        json={
            "name": f"Clave {uuid.uuid4().hex[:6]}",
            "kind": "ssh_key",
            "username": sftp.username,
            "private_key": sftp.private_key,
        }
        | extra,
    )


def test_credenciales_con_clave_ssh(
    programador: TestClient, sftp_server: SftpParams, migrated_engine: Engine
) -> None:
    sin_clave = programador.post(
        "/api/v1/db-credentials", json={"name": "X", "kind": "ssh_key", "username": "u"}
    )
    assert sin_clave.status_code == 422
    mala = _clave_ssh(programador, sftp_server, private_key="no es una clave")
    assert mala.status_code == 422
    assert mala.json()["error"]["code"] == "invalid_credential"
    con_frase = _clave_ssh(programador, sftp_server, password="frase")
    assert con_frase.status_code == 422
    assert "no está cifrada" in con_frase.text

    creada = _clave_ssh(programador, sftp_server)
    assert creada.status_code == 201, creada.text
    datos = creada.json()
    assert datos["kind"] == "ssh_key"
    assert "private_key" not in datos
    with Session(migrated_engine) as db:
        fila = db.get(DbCredential, datos["id"])
        assert fila is not None
        assert fila.private_key_encrypted is not None
        assert "PRIVATE KEY" not in fila.private_key_encrypted

    # Cambiar el nombre no toca la clave; una clave que no vale, no se guarda.
    cambio = programador.patch(
        f"/api/v1/db-credentials/{datos['id']}", json={"name": "Clave renombrada"}
    )
    assert cambio.status_code == 200, cambio.text
    otra = programador.patch(
        f"/api/v1/db-credentials/{datos['id']}", json={"private_key": "tampoco"}
    )
    assert otra.status_code == 422

    # Una clave SSH no sirve para una conexión a una BBDD ni para una carpeta de red.
    servidor = programador.post(
        "/api/v1/db-servers",
        json={"name": "PG", "engine": "postgresql", "host": "pg", "database": "x"},
    ).json()
    conexion = programador.post(
        "/api/v1/connections",
        json={"name": "C", "server_id": servidor["id"], "credential_id": datos["id"]},
    )
    assert conexion.status_code == 409
    assert conexion.json()["error"]["code"] == "credential_kind"
    smb = programador.post(
        "/api/v1/delivery-targets",
        json={"name": "S", "kind": "smb", "address": r"\\a\b", "credential_id": datos["id"]},
    )
    assert smb.status_code == 422
    assert "solo sirve para destinos SFTP" in smb.text


def test_destino_sftp_con_huella_y_clave(
    programador: TestClient, sftp_server: SftpParams, migrated_engine: Engine
) -> None:
    clave = _clave_ssh(programador, sftp_server).json()
    sin_guardar = {"kind": "sftp", "address": sftp_server.address(), "credential_id": clave["id"]}
    prueba = programador.post("/api/v1/delivery-targets/test", json=sin_guardar).json()
    assert prueba["ok"] is True, prueba
    pasos = {s["key"]: s for s in prueba["steps"]}
    assert list(pasos) == ["dns", "tcp", "host_key", "session", "write"]
    assert pasos["host_key"]["status"] == "warning"  # aún no está aceptada
    huella = pasos["host_key"]["detail"]["fingerprint"]
    assert huella.startswith("SHA256:")
    assert "con clave" in pasos["session"]["message"]

    destino = programador.post(
        "/api/v1/delivery-targets",
        json={"name": "SFTP", **sin_guardar, "options": {"host_key": huella}},
    )
    assert destino.status_code == 201, destino.text
    guardada = programador.post(f"/api/v1/delivery-targets/{destino.json()['id']}/test").json()
    assert guardada["ok"] is True
    assert next(s for s in guardada["steps"] if s["key"] == "host_key")["status"] == "ok"

    cambiada = programador.post(
        "/api/v1/delivery-targets/test",
        json=sin_guardar | {"options": {"host_key": "SHA256:" + "A" * 43}},
    ).json()
    paso = next(s for s in cambiada["steps"] if s["status"] == "failed")
    assert (paso["key"], paso["code"]) == ("host_key", "SFTP-huella")

    sin_carpeta = programador.post(
        "/api/v1/delivery-targets/test",
        json=sin_guardar | {"address": sftp_server.address("noexiste")},
    ).json()
    paso = next(s for s in sin_carpeta["steps"] if s["status"] == "failed")
    assert (paso["key"], paso["code"]) == ("write", "SFTP-carpeta")


def test_destino_ftps(programador: TestClient, ftps: tuple[FakeFtp, str]) -> None:
    servidor, ca = ftps
    credencial = programador.post(
        "/api/v1/db-credentials",
        json={"name": "FTP", "username": FTP_USER, "password": FTP_PASSWORD},
    ).json()
    cuerpo = {
        "kind": "ftp",
        "address": f"ftp://localhost:{servidor.port}/entrada",
        "credential_id": credencial["id"],
        "options": {"ca_pem": ca},
    }
    prueba = programador.post("/api/v1/delivery-targets/test", json=cuerpo).json()
    assert prueba["ok"] is True, prueba
    assert [s["key"] for s in prueba["steps"]] == ["dns", "tcp", "tls", "session", "write"]
    assert list((servidor.root / "entrada").iterdir()) == []

    sin_ca = programador.post("/api/v1/delivery-targets/test", json=cuerpo | {"options": {}}).json()
    paso = next(s for s in sin_ca["steps"] if s["status"] == "failed")
    assert paso["key"] == "tls"
    assert paso["code"] == "TLS-CA"

    sin_tls = programador.post(
        "/api/v1/delivery-targets/test", json=cuerpo | {"options": {"tls": False}}
    ).json()
    paso = next(s for s in sin_tls["steps"] if s["status"] == "failed")
    assert paso["key"] == "session"  # el servidor exige TLS


def test_envios_a_sftp_y_ftps_tras_la_ejecucion_planificada(  # noqa: PLR0917
    programador: TestClient,
    fuente: DbParams,
    sftp_server: SftpParams,
    ftps: tuple[FakeFtp, str],
    jobs: Jobs,
    worker: Worker,
    migrated_engine: Engine,
) -> None:
    clave = _clave_ssh(programador, sftp_server).json()
    contrasena = programador.post(
        "/api/v1/db-credentials",
        json={"name": "SFTP", "username": sftp_server.username, "password": sftp_server.password},
    ).json()
    prueba = programador.post(
        "/api/v1/delivery-targets/test",
        json={"kind": "sftp", "address": sftp_server.address(), "credential_id": clave["id"]},
    ).json()
    huella = next(s for s in prueba["steps"] if s["key"] == "host_key")["detail"]["fingerprint"]

    def destino(nombre: str, **cuerpo: Any) -> int:
        respuesta = programador.post("/api/v1/delivery-targets", json={"name": nombre, **cuerpo})
        assert respuesta.status_code == 201, respuesta.text
        return int(respuesta.json()["id"])

    sftp_clave = destino(
        "SFTP con clave",
        kind="sftp",
        address=sftp_server.address(),
        credential_id=clave["id"],
        options={"host_key": huella},
    )
    sftp_sin_huella = destino(
        "SFTP sin huella",
        kind="sftp",
        address=sftp_server.address(),
        credential_id=contrasena["id"],
    )
    servidor, ca = ftps
    ftp_credencial = programador.post(
        "/api/v1/db-credentials",
        json={"name": "FTP", "username": FTP_USER, "password": FTP_PASSWORD},
    ).json()
    ftp_tls = destino(
        "FTPS",
        kind="ftp",
        address=f"ftp://localhost:{servidor.port}/entrada",
        credential_id=ftp_credencial["id"],
        options={"ca_pem": ca},
    )

    qid = _query(programador, fuente)["id"]
    _plan(programador, qid, hasta=3)
    carpeta = f"pruebas-{uuid.uuid4().hex[:6]}"
    for nombre, tipo, target_id in (
        ("SFTP", "sftp", sftp_clave),
        ("Sin huella", "sftp", sftp_sin_huella),
        ("FTPS", "ftp", ftp_tls),
    ):
        respuesta = programador.post(
            f"/api/v1/queries/{qid}/deliveries",
            json={
                "name": nombre,
                "kind": tipo,
                "target_id": target_id,
                "export_format": "csv",
                "file_name": "numeros",
                "options": {"folder": f"{carpeta}/{{param.hasta}}"},
            },
        )
        assert respuesta.status_code == 201, respuesta.text

    _fire(jobs, qid)
    _wait(migrated_engine, qid, _finished)
    runs = {r["delivery_name"]: r for r in _runs(programador, qid, lambda r: _terminadas(r, 3))}
    assert runs["SFTP"]["status"] == "success", runs["SFTP"]["error"]
    assert runs["SFTP"]["detail"]["path"].endswith(f"/subidas/{carpeta}/3/numeros.csv")
    assert runs["FTPS"]["status"] == "success", runs["FTPS"]["error"]
    assert runs["FTPS"]["detail"]["path"].endswith(f"/entrada/{carpeta}/3/numeros.csv")
    destino_ftp = servidor.root / "entrada" / carpeta / "3"
    assert [p.name for p in destino_ftp.iterdir()] == ["numeros.csv"]
    assert len(destino_ftp.joinpath("numeros.csv").read_text("utf-8-sig").splitlines()) == 4
    # Sin huella guardada no se entrega ni se reintenta.
    assert runs["Sin huella"]["status"] == "failed"
    assert runs["Sin huella"]["attempt"] == 1
    assert "huella" in runs["Sin huella"]["error"]


@pytest.fixture
def servicio_rest() -> Iterator[Receiver]:
    with receiver() as r:
        yield r


def test_destino_rest_sin_y_con_credencial(
    programador: TestClient, servicio_rest: Receiver
) -> None:
    abierto = {"kind": "rest", "address": f"{servicio_rest.url}/api/ficheros"}
    prueba = programador.post("/api/v1/delivery-targets/test", json=abierto).json()
    assert prueba["ok"] is True, prueba
    assert [s["key"] for s in prueba["steps"]] == ["dns", "tcp", "tls", "request"]
    assert servicio_rest.requests == []  # sin ruta de prueba no se pide nada
    creado = programador.post("/api/v1/delivery-targets", json={"name": "REST", **abierto})
    assert creado.status_code == 201, creado.text
    assert creado.json()["credential"] is None
    assert creado.json()["options"]["method"] == "POST"

    con_token = abierto | {"options": {"auth": "bearer", "test_path": "/salud"}}
    sin_credencial = programador.post(
        "/api/v1/delivery-targets", json={"name": "REST 2", **con_token}
    )
    assert sin_credencial.status_code == 422
    assert "Elige la credencial" in sin_credencial.json()["error"]["message"]
    token = programador.post(
        "/api/v1/db-credentials",
        json={"name": "Token REST", "username": "envios", "password": "tok-123"},
    ).json()
    prueba = programador.post(
        "/api/v1/delivery-targets/test", json=con_token | {"credential_id": token["id"]}
    ).json()
    assert prueba["ok"] is True, prueba
    assert servicio_rest.last.path == "/salud"
    assert servicio_rest.last.headers["Authorization"] == "Bearer tok-123"
    servicio_rest.reply(403)
    prueba = programador.post(
        "/api/v1/delivery-targets/test", json=con_token | {"credential_id": token["id"]}
    ).json()
    paso = next(s for s in prueba["steps"] if s["status"] == "failed")
    assert (paso["key"], paso["code"]) == ("request", "REST-auth")


def test_envio_rest_tras_la_ejecucion_planificada(  # noqa: PLR0917
    programador: TestClient,
    fuente: DbParams,
    servicio_rest: Receiver,
    jobs: Jobs,
    worker: Worker,
    migrated_engine: Engine,
) -> None:
    def destino(nombre: str, ruta: str, **opciones: Any) -> int:
        respuesta = programador.post(
            "/api/v1/delivery-targets",
            json={
                "name": nombre,
                "kind": "rest",
                "address": f"{servicio_rest.url}{ruta}",
                "options": opciones,
            },
        )
        assert respuesta.status_code == 201, respuesta.text
        return int(respuesta.json()["id"])

    cuerpo = destino("Cuerpo JSON", "/json", method="PUT", body="file")
    caido = destino("Caído", "/caido")
    qid = _query(programador, fuente)["id"]
    con_carpeta = programador.post(
        f"/api/v1/queries/{qid}/deliveries",
        json={"name": "X", "kind": "rest", "target_id": cuerpo, "options": {"folder": "a"}},
    )
    assert con_carpeta.status_code == 422  # REST no tiene carpetas
    for nombre, target_id in (("JSON", cuerpo), ("Caído", caido)):
        respuesta = programador.post(
            f"/api/v1/queries/{qid}/deliveries",
            json={
                "name": nombre,
                "kind": "rest",
                "target_id": target_id,
                "export_format": "json",
                "file_name": "numeros-{param.hasta}",
            },
        )
        assert respuesta.status_code == 201, respuesta.text
    # El servicio «caído» responde 503 en los dos intentos (max_retries=1).
    for _ in range(2):
        servicio_rest.reply(503, {"error": "mantenimiento"}, path="/caido")
    _plan(programador, qid, hasta=3)

    _fire(jobs, qid)
    _wait(migrated_engine, qid, _finished)
    runs = {r["delivery_name"]: r for r in _runs(programador, qid, lambda r: _terminadas(r, 2))}
    assert runs["JSON"]["status"] == "success", runs["JSON"]["error"]
    assert runs["JSON"]["detail"]["path"] == f"PUT {servicio_rest.url}/json → 201"
    recibido = next(r for r in servicio_rest.requests if r.path == "/json")
    assert recibido.headers["Content-Type"] == "application/json"
    assert "numeros-3.json" in recibido.headers["Content-Disposition"]
    filas = json.loads(recibido.body)
    assert isinstance(filas, list)
    assert len(filas) == 3
    assert runs["Caído"]["status"] == "failed"
    assert runs["Caído"]["attempt"] == 2
    assert "503" in runs["Caído"]["error"]

    # Reenviar: el servicio ya responde y la entrega nueva sale bien con el mismo resultado.
    reenvio = programador.post(
        f"/api/v1/queries/{qid}/deliveries/runs/{runs['Caído']['id']}/resend"
    )
    assert reenvio.status_code == 202, reenvio.text
    nueva = reenvio.json()
    assert nueva["status"] == "queued"
    assert nueva["triggered_by"] == "programador"
    assert nueva["snapshot_id"] == runs["Caído"]["snapshot_id"]
    todas = _runs(programador, qid, lambda r: _terminadas(r, 3))
    hecha = next(r for r in todas if r["id"] == nueva["id"])
    assert hecha["status"] == "success", hecha["error"]
    assert next(r for r in todas if r["id"] == runs["Caído"]["id"])["status"] == "failed"
    eventos = _audit(migrated_engine, "delivery.resend")
    assert (eventos[-1].detail or {}).get("resent_run_id") == runs["Caído"]["id"]
    otra = programador.post(f"/api/v1/queries/{qid}/deliveries/runs/999999/resend")
    assert otra.status_code == 404
