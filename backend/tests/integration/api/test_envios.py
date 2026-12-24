"""Envíos por correo de las consultas planificadas (#100): worker, SMTP en proceso y API."""

from __future__ import annotations

import csv
import io
import re
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from dramatiq import Worker
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from cuadro_mando.config import MailSettings, Settings, WorkerSettings
from cuadro_mando.db.models import AppConfig, AuditEvent, SnapshotStatus
from cuadro_mando.jobs.scheduler import Scheduler
from cuadro_mando.jobs.tasks import Jobs
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_jobs import _finished, _query, _wait
from tests.support.containers import DbParams
from tests.support.smtp import FakeSmtp

AddUser = Callable[..., int]
AddRole = Callable[..., int]

PUBLIC_URL = "https://cuadro.empresa.es"


@pytest.fixture
def smtp() -> Iterator[FakeSmtp]:
    with FakeSmtp() as server:
        yield server


@pytest.fixture
def max_adjunto() -> int:
    """Tamaño máximo de los adjuntos (MB); 0 fuerza el enlace público."""
    return 10


@pytest.fixture
def settings(
    settings: Settings, smtp: FakeSmtp, max_adjunto: int, migrated_engine: Engine
) -> Settings:
    with Session(migrated_engine) as db, db.begin():
        db.execute(delete(AppConfig).where(AppConfig.name == "settings.mail"))
    worker_settings = WorkerSettings(
        queue=f"pruebas-{uuid.uuid4().hex[:8]}",
        min_backoff_seconds=1,
        max_backoff_seconds=1,
        busy_retry_seconds=1,
        max_retries=1,
        threads=2,
    )
    mail = MailSettings(
        enabled=True,
        host="127.0.0.1",
        port=smtp.port,
        security="none",  # type: ignore[arg-type]
        from_address="cuadro@empresa.es",
        allowed_domains=["empresa.es"],
        public_url=PUBLIC_URL,
    ).model_copy(update={"max_attachment_mb": max_adjunto})
    return settings.model_copy(update={"worker": worker_settings, "mail": mail})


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


def _plan(client: TestClient, qid: int, hasta: int = 5, **extra: Any) -> None:
    body = {"cron": "0 6 * * *", "values": {"hasta": hasta}, "max_retries": 0} | extra
    respuesta = client.put(f"/api/v1/queries/{qid}/schedule", json=body)
    assert respuesta.status_code == 200, respuesta.text


def _envio(client: TestClient, qid: int, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "Números para Ana",
        "kind": "email",
        "export_format": "csv",
        "options": {"to": ["ana@empresa.es"]},
    } | extra
    respuesta = client.post(f"/api/v1/queries/{qid}/deliveries", json=body)
    assert respuesta.status_code == 201, respuesta.text
    datos: dict[str, Any] = respuesta.json()
    return datos


def _otra(client: TestClient, connection_id: int, sql: str) -> dict[str, Any]:
    """Otra consulta con la misma conexión (``_query`` crea un servidor cada vez)."""
    respuesta = client.post(
        "/api/v1/queries",
        json={
            "name": f"Otra {uuid.uuid4().hex[:6]}",
            "connection_id": connection_id,
            "sql": sql,
            "parameters": [{"name": "hasta", "type": "integer", "default": 10}],
        },
    )
    assert respuesta.status_code == 201, respuesta.text
    datos: dict[str, Any] = respuesta.json()
    return datos


def _fire(worker_jobs: Jobs, qid: int) -> None:
    Scheduler(worker_jobs).fire(qid)


def _runs(
    client: TestClient, qid: int, done: Callable[[list[dict[str, Any]]], bool], timeout: float = 30
) -> list[dict[str, Any]]:
    deadline = time.monotonic() + timeout
    while True:
        runs: list[dict[str, Any]] = client.get(f"/api/v1/queries/{qid}/deliveries/runs").json()
        if done(runs):
            return runs
        if time.monotonic() > deadline:
            pytest.fail(f"Tiempo agotado; entregas: {runs}")
        time.sleep(0.3)


def _terminadas(runs: list[dict[str, Any]], count: int = 1) -> bool:
    return len([r for r in runs if r["status"] in {"success", "failed", "skipped"}]) >= count


def _audit(engine: Engine, action: str) -> list[AuditEvent]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)
            )
        )


def test_envio_por_correo_tras_la_ejecucion_planificada(  # noqa: PLR0917
    programador: TestClient,
    fuente: DbParams,
    jobs: Jobs,
    worker: Worker,
    smtp: FakeSmtp,
    migrated_engine: Engine,
) -> None:
    consulta = _query(programador, fuente)
    qid = consulta["id"]
    _plan(programador, qid, hasta=5)
    envio = _envio(
        programador,
        qid,
        file_name="numeros-{param.hasta}-{fecha:%Y%m%d}",
        options={
            "to": ["ana@empresa.es"],
            "bcc": ["jefe@empresa.es"],
            "subject": "Números hasta {param.hasta}",
            "csv_delimiter": ";",
        },
    )
    assert envio["options"]["subject"] == "Números hasta {param.hasta}"
    assert envio["last_run"] is None

    # «Ejecutar ahora» no envía nada.
    assert programador.post(f"/api/v1/queries/{qid}/run").status_code == 202
    _wait(migrated_engine, qid, _finished)

    _fire(jobs, qid)
    snapshots = _wait(migrated_engine, qid, lambda s: _finished(s, 2))
    assert snapshots[1].status == SnapshotStatus.SUCCESS, snapshots[1].error

    runs = _runs(programador, qid, _terminadas)
    assert len(runs) == 1
    run = runs[0]
    assert run["status"] == "success", run["error"]
    assert run["snapshot_id"] == snapshots[1].id
    assert run["row_count"] == 5
    assert run["file_name"].startswith("numeros-5-")
    assert run["file_name"].endswith(".csv")
    assert run["detail"]["attached"] is True
    assert run["link"] is None

    correo = smtp.wait()[0]
    assert len(smtp.received) == 1
    assert correo.subject == "Números hasta 5"
    assert sorted(correo.recipients) == ["ana@empresa.es", "jefe@empresa.es"]
    assert "jefe" not in str(correo.message["To"])
    adjuntos = correo.attachments()
    assert list(adjuntos) == [run["file_name"]]
    filas = list(
        csv.reader(io.StringIO(adjuntos[run["file_name"]].decode("utf-8-sig")), delimiter=";")
    )
    assert len(filas) == 6  # cabecera y 5 filas
    assert "5 filas" in correo.text

    lista = programador.get(f"/api/v1/queries/{qid}/deliveries").json()
    assert lista["can_manage"] is True
    assert lista["scheduled"] is True
    assert lista["parameters"] == ["hasta"]
    assert lista["mail"]["allowed_domains"] == ["empresa.es"]
    assert lista["items"][0]["last_run"]["status"] == "success"

    eventos = _audit(migrated_engine, "delivery.send")
    assert len(eventos) == 1
    assert eventos[0].result == "success"
    assert eventos[0].object_id == str(qid)
    assert eventos[0].detail is not None
    assert eventos[0].detail["rows"] == 5
    assert eventos[0].detail["to"] == ["ana@empresa.es"]


@pytest.mark.parametrize("max_adjunto", [0])
def test_fichero_grande_con_enlace_publico(  # noqa: PLR0917
    programador: TestClient,
    new_client: Callable[[], TestClient],
    fuente: DbParams,
    jobs: Jobs,
    worker: Worker,
    smtp: FakeSmtp,
    migrated_engine: Engine,
) -> None:
    consulta = _query(programador, fuente)
    qid = consulta["id"]
    _plan(programador, qid, hasta=3)
    _envio(programador, qid, options={"to": ["ana@empresa.es"], "zip": True})

    _fire(jobs, qid)
    run = _runs(programador, qid, _terminadas)[0]
    assert run["status"] == "success", run["error"]
    assert run["file_name"].endswith(".zip")
    assert run["link"]["active"] is True
    assert run["link"]["downloads"] == 0

    correo = smtp.wait()[0]
    assert correo.attachments() == {}
    enlace = re.search(rf"{re.escape(PUBLIC_URL)}(/api/v1/public/files/\S+)", correo.text)
    assert enlace is not None, correo.text
    assert "demasiado grande" in correo.text

    anonimo = new_client()
    descarga = anonimo.get(enlace.group(1))
    assert descarga.status_code == 200, descarga.text
    assert descarga.headers["content-type"] == "application/zip"
    assert run["file_name"] in descarga.headers["content-disposition"]
    assert descarga.content.startswith(b"PK")

    run = programador.get(f"/api/v1/queries/{qid}/deliveries/runs").json()[0]
    assert run["link"]["downloads"] == 1

    revocar = programador.delete(f"/api/v1/queries/{qid}/deliveries/runs/{run['id']}/link")
    assert revocar.status_code == 200, revocar.text
    assert revocar.json()["link"]["active"] is False
    caducado = anonimo.get(enlace.group(1))
    assert caducado.status_code == 410
    assert caducado.json()["error"]["code"] == "link_expired"
    assert anonimo.get("/api/v1/public/files/no-existe").status_code == 404

    descargas = _audit(migrated_engine, "delivery.download")
    assert [e.result for e in descargas] == ["success", "failure"]
    assert all(e.username is None for e in descargas)
    assert len(_audit(migrated_engine, "delivery.link_revoke")) == 1


def test_permisos_y_validacion(  # noqa: PLR0917
    client: TestClient,
    new_client: Callable[[], TestClient],
    add_user: AddUser,
    add_role: AddRole,
    fuente: DbParams,
    migrated_engine: Engine,
) -> None:
    autor = add_user("autora")
    add_role("Autores", ["queries.create", "connections.manage"], users=[autor])
    login(client, "autora", USER_PASSWORD)
    consulta = _query(client, fuente)
    qid = consulta["id"]
    base = f"/api/v1/queries/{qid}/deliveries"
    cuerpo = {
        "name": "x",
        "kind": "email",
        "export_format": "csv",
        "options": {"to": ["a@empresa.es"]},
    }

    # Editar la consulta deja ver los envíos, pero programarlos pide el permiso.
    assert client.get(base).json()["can_manage"] is False
    assert client.post(base, json=cuerpo).status_code == 403

    otro = new_client()
    add_user("ajena")
    login(otro, "ajena", USER_PASSWORD)
    assert otro.get(base).status_code == 404

    add_role("Programadores", ["deliveries.manage"], users=[autor])
    casos: list[tuple[dict[str, Any], str]] = [
        ({"options": {"to": ["a@fuera.com"]}}, "solo se puede enviar a empresa.es"),
        ({"file_name": "datos-{param.nada}"}, "no tiene el parámetro «nada»"),
        ({"options": {"to": ["a@empresa.es"], "subject": "{fecha:YYYY}"}}, "Formato de fecha"),
        ({"options": {"to": ["a@empresa.es"], "failure_emails": ["b@fuera.com"]}}, "fuera.com"),
        ({"options": {}}, "to"),
    ]
    for cambio, problema in casos:
        respuesta = client.post(base, json=cuerpo | cambio)
        assert respuesta.status_code == 422, (cambio, respuesta.text)
        assert respuesta.json()["error"]["code"] == "invalid_delivery"
        assert problema in str(respuesta.json()["error"]["detail"]), respuesta.text
    rest = client.post(base, json=cuerpo | {"kind": "rest"})
    assert rest.status_code == 422
    assert "aún no está disponible" in rest.text
    smb = client.post(base, json=cuerpo | {"kind": "smb"})
    assert smb.status_code == 422
    assert "Elige el destino" in smb.text

    creado = client.post(base, json=cuerpo)
    assert creado.status_code == 201, creado.text
    did = creado.json()["id"]
    assert creado.json()["created_by"] == "autora"
    cambiado = client.put(
        f"{base}/{did}", json=cuerpo | {"export_format": "xlsx", "enabled": False}
    )
    assert cambiado.status_code == 200, cambiado.text
    assert (cambiado.json()["export_format"], cambiado.json()["enabled"]) == ("xlsx", False)
    assert client.put(f"{base}/999999", json=cuerpo).status_code == 404
    assert client.delete(f"{base}/{did}").status_code == 204
    assert client.get(base).json()["items"] == []

    [actualizado] = _audit(migrated_engine, "delivery.update")
    assert actualizado.detail is not None
    assert actualizado.detail["changes"]["export_format"] == {"before": "csv", "after": "xlsx"}
    assert len(_audit(migrated_engine, "delivery.create")) == 1
    assert len(_audit(migrated_engine, "delivery.delete")) == 1


def test_aviso_si_falla_y_omitir_sin_filas(  # noqa: PLR0917
    programador: TestClient,
    fuente: DbParams,
    jobs: Jobs,
    worker: Worker,
    smtp: FakeSmtp,
    migrated_engine: Engine,
) -> None:
    # Sin filas y con «omitir si no hay filas»: no se envía nada.
    vacia = _query(programador, fuente)
    _plan(programador, vacia["id"], hasta=0)
    _envio(programador, vacia["id"], skip_empty=True)
    _fire(jobs, vacia["id"])
    run = _runs(programador, vacia["id"], _terminadas)[0]
    assert (run["status"], run["row_count"]) == ("skipped", 0)

    # La ejecución planificada falla: aviso a quien lo ha pedido, sin entregas.
    mala = _otra(
        programador, vacia["connection"]["id"], "SELECT * FROM jobs_src.no_existe WHERE 1 = :hasta"
    )
    _plan(programador, mala["id"], max_retries=0)
    _envio(
        programador,
        mala["id"],
        options={"to": ["ana@empresa.es"], "failure_emails": ["guardia@empresa.es"]},
    )
    _fire(jobs, mala["id"])
    snapshots = _wait(migrated_engine, mala["id"], _finished)
    assert snapshots[0].status == SnapshotStatus.FAILED

    aviso = smtp.wait()[0]
    assert aviso.recipients == ["guardia@empresa.es"]
    assert aviso.subject == f"Ha fallado la consulta planificada «{mala['name']}»"
    assert "no_existe" in aviso.text
    assert programador.get(f"/api/v1/queries/{mala['id']}/deliveries/runs").json() == []
    assert len(smtp.received) == 1


def test_direccion_rechazada_por_el_servidor(  # noqa: PLR0917
    programador: TestClient,
    fuente: DbParams,
    jobs: Jobs,
    worker: Worker,
    smtp: FakeSmtp,
    migrated_engine: Engine,
) -> None:
    smtp.reject("baja@empresa.es")
    consulta = _query(programador, fuente)
    _plan(programador, consulta["id"])
    _envio(programador, consulta["id"], options={"to": ["baja@empresa.es"]})
    _fire(jobs, consulta["id"])
    run = _runs(programador, consulta["id"], _terminadas)[0]
    # Un rechazo permanente (5xx) no se reintenta.
    assert (run["status"], run["attempt"]) == ("failed", 1)
    assert "rechaza" in run["error"]
    [evento] = _audit(migrated_engine, "delivery.send")
    assert evento.result == "failure"


def test_prueba_del_correo_desde_configuracion(
    client: TestClient, add_user: AddUser, add_role: AddRole, smtp: FakeSmtp
) -> None:
    add_role("Sistemas", ["settings.manage"], users=[add_user("sistemas")])
    login(client, "sistemas", USER_PASSWORD)
    grupos = {g["group"]: g for g in client.get("/api/v1/settings").json()}
    assert grupos["mail"]["title"] == "Correo"

    valores = {"host": "127.0.0.1", "port": smtp.port, "security": "none"}
    respuesta = client.post(
        "/api/v1/settings/mail/test", json={"values": valores, "to": "ana@empresa.es"}
    )
    assert respuesta.status_code == 200, respuesta.text
    resultado = respuesta.json()
    assert resultado["ok"] is True, resultado
    assert [s["key"] for s in resultado["steps"]] == [
        "config",
        "dns",
        "tcp",
        "tls",
        "session",
        "send",
    ]
    assert smtp.wait()[0].recipients == ["ana@empresa.es"]

    fuera = client.post("/api/v1/settings/mail/test", json={"values": valores, "to": "x@fuera.com"})
    assert fuera.json()["ok"] is False
    assert fuera.json()["steps"][0]["code"] == "CORREO-dominio"
