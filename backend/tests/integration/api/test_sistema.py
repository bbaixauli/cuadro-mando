"""Estado del sistema (GET /system/status) contra la BBDD interna y el Redis de pruebas."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
import redis
from fastapi.testclient import TestClient

from cuadro_mando.jobs import heartbeat
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.support.containers import DbParams
from tests.support.receiver import receiver

pytestmark = pytest.mark.integration

AddUser = Callable[..., int]
AddRole = Callable[..., int]
ENGINES = {"postgres": "postgresql", "mariadb": "mysql", "oracle": "oracle"}


@pytest.fixture
def redis_client(redis_url: str) -> Iterator[redis.Redis]:
    client = redis.Redis.from_url(redis_url)
    yield client
    for key in client.scan_iter(match=f"{heartbeat.PREFIX}:*"):
        client.delete(key)
    client.close()


@pytest.fixture
def admin(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    add_role("Sistemas", ["connections.manage"], users=[add_user("sistemas")])
    login(client, "sistemas", USER_PASSWORD)
    return client


def _sections(client: TestClient) -> dict[str, dict[str, Any]]:
    respuesta = client.get("/api/v1/system/status")
    assert respuesta.status_code == 200, respuesta.text
    return {s["key"]: s for s in respuesta.json()["sections"]}


def _steps(section: dict[str, Any]) -> dict[str, str]:
    return {p["key"]: p["status"] for p in section["steps"]}


def test_estado_sin_workers(admin: TestClient, redis_client: redis.Redis) -> None:
    secciones = _sections(admin)

    assert secciones["database"]["status"] == "ok"
    assert _steps(secciones["database"]) == {"connect": "ok", "migrations": "ok"}
    assert secciones["storage"]["status"] in {"ok", "warning"}  # poco disco en la máquina
    assert secciones["secrets"]["status"] == "ok"
    assert secciones["redis"]["status"] in {"ok", "warning"}
    procesos = secciones["processes"]
    assert procesos["status"] == "failed"
    workers = next(p for p in procesos["steps"] if p["key"] == "workers")
    assert workers["code"] == "WORKER-ninguno"
    assert "worker" in workers["hint"]
    # Sin consultas planificadas, que no haya planificador no es un fallo.
    assert _steps(procesos)["scheduler"] == "ok"
    assert secciones["ldap"]["status"] == "skipped"
    assert secciones["ldap"]["disabled"] == "Desactivado."
    assert secciones["llm"]["status"] == "skipped"


def test_estado_con_workers_y_conexiones(
    admin: TestClient, redis_client: redis.Redis, internal_db: DbParams
) -> None:
    heartbeat.beat(redis_client, "worker", "worker-1:7")
    heartbeat.beat(redis_client, "scheduler", "planificador-1:8")
    server = admin.post(
        "/api/v1/db-servers",
        json={
            "name": "Interna",
            "engine": ENGINES[internal_db.engine],
            "host": internal_db.host,
            "port": internal_db.port,
            "database": internal_db.database,
        },
    ).json()
    for nombre, clave in (("Buena", internal_db.password), ("Mala", "incorrecta")):
        credencial = admin.post(
            "/api/v1/db-credentials",
            json={"name": nombre, "username": internal_db.user, "password": clave},
        ).json()
        respuesta = admin.post(
            "/api/v1/connections",
            json={
                "name": f"Fuente {nombre}",
                "server_id": server["id"],
                "credential_id": credencial["id"],
            },
        )
        assert respuesta.status_code == 201, respuesta.text

    secciones = _sections(admin)

    procesos = secciones["processes"]
    assert procesos["status"] == "ok"
    assert "worker-1:7" in procesos["steps"][0]["message"]
    fuentes = {s["title"]: s for s in secciones.values() if s["group"] == "sources"}
    assert fuentes["Fuente Buena"]["status"] in {"ok", "warning"}
    mala = fuentes["Fuente Mala"]
    assert mala["status"] == "failed"
    assert _steps(mala)["auth"] == "failed"
    assert _steps(mala)["tcp"] == "ok"


def test_requiere_permiso(client: TestClient, add_user: AddUser) -> None:
    add_user("lector")
    login(client, "lector", USER_PASSWORD)

    assert client.get("/api/v1/system/status").status_code == 403


def test_estado_con_destinos_de_los_envios(admin: TestClient) -> None:
    with receiver() as servicio:
        creado = admin.post(
            "/api/v1/delivery-targets",
            json={
                "name": "API de pruebas",
                "kind": "rest",
                "address": f"{servicio.url}/subir",
                "options": {"test_path": "/salud"},
            },
        )
        assert creado.status_code == 201, creado.text
        inactivo = admin.post(
            "/api/v1/delivery-targets",
            json={
                "name": "API apagada",
                "kind": "rest",
                "address": f"{servicio.url}/otra",
                "is_active": False,
            },
        )
        assert inactivo.status_code == 201, inactivo.text
        secciones = _sections(admin)
    destinos = {s["title"]: s for s in secciones.values() if s["group"] == "targets"}
    assert list(destinos) == ["API de pruebas"]  # solo los activos
    assert destinos["API de pruebas"]["status"] == "warning"  # localhost: aviso en el DNS
    assert _steps(destinos["API de pruebas"])["request"] == "ok"
    assert servicio.requests[-1].path == "/salud"


def test_estado_con_una_fuente_rest(admin: TestClient) -> None:
    with receiver() as servicio:
        servidor = admin.post(
            "/api/v1/db-servers",
            json={
                "name": "API REST",
                "engine": "rest",
                "base_url": f"{servicio.url}/api",
                "rest": {"auth": "none", "check_path": "estado"},
            },
        )
        assert servidor.status_code == 201, servidor.text
        conexion = admin.post(
            "/api/v1/connections", json={"name": "Fuente REST", "server_id": servidor.json()["id"]}
        )
        assert conexion.status_code == 201, conexion.text
        secciones = _sections(admin)
    fuentes = {s["title"]: s for s in secciones.values() if s["group"] == "sources"}
    assert fuentes["Fuente REST"]["status"] == "ok", fuentes["Fuente REST"]
    assert _steps(fuentes["Fuente REST"]) == {"request": "ok"}
    assert servicio.requests[-1].path == "/api/estado"
