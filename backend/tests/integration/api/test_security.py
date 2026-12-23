"""Seguridad de fila: combinaciones de roles, sin regla, exentos y todas las vías de acceso."""

# ruff: noqa: F811 (las fixtures importadas se usan como parámetros)

from __future__ import annotations

import csv
import io
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from dramatiq import Worker
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.config import Settings, WorkerSettings
from cuadro_mando.db.models import AuditEvent, User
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
NewClient = Callable[[], TestClient]

PROVINCIAS = {"Valencia", "Alicante", "Castellón"}


@pytest.fixture
def settings(settings: Settings) -> Settings:
    datasets = settings.datasets.model_copy(update={"export_sync_max_rows": 150})
    worker = WorkerSettings(queue=f"pruebas-{uuid.uuid4().hex[:8]}")
    return settings.model_copy(update={"datasets": datasets, "worker": worker})


@pytest.fixture
def worker(settings: Settings) -> Iterator[Worker]:
    jobs = Jobs(settings)
    w = Worker(jobs.broker, queues={settings.worker.queue}, worker_threads=1, worker_timeout=100)
    w.start()
    yield w
    w.stop(timeout=10_000)
    jobs.close()


class Escenario:
    def __init__(self, autor: TestClient, dataset: int, query_id: int) -> None:
        self.autor = autor
        self.dataset = dataset
        self.query_id = query_id
        self.roles: dict[str, int] = {}
        self.clients: dict[str, TestClient] = {}


@pytest.fixture
def escenario(  # noqa: PLR0917
    app: FastAPI,
    migrated_engine: Engine,
    autor: TestClient,
    consulta: dict[str, Any],
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
) -> Escenario:
    _materialize(app, migrated_engine, consulta["id"])
    e = Escenario(autor, _dataset_id(autor, consulta["id"]), consulta["id"])
    usuarios = {
        "ana": ["Valencia"],
        "luis": ["Comerciales"],
        "eva": ["Valencia", "Comerciales"],
        "marta": ["Sin reglas"],
        "jefe": ["Dirección", "Valencia"],
        "nadie": [],
    }
    ids = {u: add_user(u) for u in usuarios}
    with Session(migrated_engine) as db, db.begin():
        db.get_one(User, ids["luis"]).attributes = {"provincia": ["Alicante", "Castellón"]}
        db.get_one(User, ids["eva"]).attributes = {"provincia": ["Castellón"]}
    for rol in ["Valencia", "Comerciales", "Sin reglas", "Dirección", "Todos"]:
        miembros = [ids[u] for u, roles in usuarios.items() if rol in roles or rol == "Todos"]
        e.roles[rol] = add_role(rol, users=miembros)
    # «Todos» da acceso a la consulta; la seguridad de fila decide qué filas ve cada uno.
    autor.put(
        f"/api/v1/sharing/query/{e.query_id}/roles/{e.roles['Todos']}",
        json={"permissions": ["view", "download"]},
    )
    for u in usuarios:
        c = new_client()
        login(c, u, USER_PASSWORD)
        e.clients[u] = c
    return e


def _configurar(e: Escenario, **extra: Any) -> dict[str, Any]:
    cuerpo = {
        "row_security": True,
        "exempt_role_ids": [e.roles["Dirección"]],
        "rules": [
            {
                "role_id": e.roles["Valencia"],
                "column": "provincia",
                "source": "fixed",
                "values": ["Valencia"],
            },
            {
                "role_id": e.roles["Comerciales"],
                "column": "provincia",
                "source": "attribute",
                "attribute": "provincia",
            },
        ],
    } | extra
    respuesta = e.autor.put(f"/api/v1/datasets/{e.dataset}/security", json=cuerpo)
    assert respuesta.status_code == 200, respuesta.text
    datos: dict[str, Any] = respuesta.json()
    return datos


def _provincias(client: TestClient, dataset: int) -> dict[str, int]:
    respuesta = client.post(
        f"/api/v1/datasets/{dataset}/query",
        json={"group_by": ["provincia"], "aggregates": [{"func": "count", "alias": "n"}]},
    )
    assert respuesta.status_code == 200, respuesta.text
    return {fila[0]: fila[1] for fila in respuesta.json()["rows"]}


def test_sin_activar_todos_ven_todo(escenario: Escenario) -> None:
    for usuario in ["ana", "marta", "nadie"]:
        assert set(_provincias(escenario.clients[usuario], escenario.dataset)) == PROVINCIAS


def test_combinaciones_de_roles_sin_regla_y_exentos(
    escenario: Escenario, migrated_engine: Engine
) -> None:
    config = _configurar(escenario)
    assert [r["column"] for r in config["rules"]] == ["provincia", "provincia"]
    assert "provincia" in config["attributes"]
    assert {c["name"] for c in config["columns"]} == {"id", "provincia", "importe", "fecha"}

    vistas = {u: set(_provincias(c, escenario.dataset)) for u, c in escenario.clients.items()}
    assert vistas == {
        "ana": {"Valencia"},  # valores fijos de su rol
        "luis": {"Alicante", "Castellón"},  # su atributo
        "eva": {"Valencia", "Castellón"},  # unión de sus dos roles
        "marta": set(),  # su rol no tiene reglas: deny by default
        "nadie": set(),
        "jefe": PROVINCIAS,  # rol exento
    }
    # Quien edita la consulta ve todo (ya ve la fuente en la vista previa).
    assert set(_provincias(escenario.autor, escenario.dataset)) == PROVINCIAS
    evento = next(
        e
        for e in Session(migrated_engine).scalars(
            select(AuditEvent).where(AuditEvent.action == "dataset.security")
        )
    )
    assert evento.detail == {
        "row_security": True,
        "rules": 2,
        "aggregation_rules": 0,
        "exempt_roles": [escenario.roles["Dirección"]],
    }


def test_regla_para_todos_y_varias_reglas_en_un_rol(escenario: Escenario) -> None:
    _configurar(
        escenario,
        exempt_role_ids=[],
        rules=[
            {"column": "provincia", "source": "fixed", "values": ["Alicante"]},
            {
                "role_id": escenario.roles["Valencia"],
                "column": "provincia",
                "source": "fixed",
                "values": ["Valencia", "Alicante"],
            },
            {
                "role_id": escenario.roles["Valencia"],
                "column": "importe",
                "source": "fixed",
                "values": ["1.50", "3.00", "4.50"],
            },
        ],
    )
    # La regla de «todos» es un grupo más: marta (sin reglas propias) ve Alicante.
    assert _provincias(escenario.clients["marta"], escenario.dataset) == {"Alicante": 100}
    # ana: Alicante (todos) o (Valencia/Alicante Y importe de los ids 1, 2 o 3). El id 1 es de
    # Alicante, el 2 de Castellón (no pasa) y el 3 de Valencia.
    assert _provincias(escenario.clients["ana"], escenario.dataset) == {
        "Alicante": 100,
        "Valencia": 1,
    }


def test_atributo_sin_valores_no_deja_ver_nada(
    escenario: Escenario, migrated_engine: Engine
) -> None:
    _configurar(escenario)
    with Session(migrated_engine) as db, db.begin():
        luis = db.scalars(select(User).where(User.username == "luis")).one()
        luis.attributes = {}
    assert _provincias(escenario.clients["luis"], escenario.dataset) == {}


def test_descargas_al_momento_y_asincronas_respetan_la_seguridad(
    escenario: Escenario, worker: Worker
) -> None:
    _configurar(escenario)
    ana = escenario.clients["ana"]

    al_momento = ana.post(f"/api/v1/datasets/{escenario.dataset}/export", json={"format": "csv"})
    assert al_momento.status_code == 200
    filas = list(csv.reader(io.StringIO(al_momento.content.decode("utf-8-sig"))))
    assert {f[1] for f in filas[1:]} == {"Valencia"}
    assert len(filas) == 101

    # luis ve 200 filas (> 150): exportación asíncrona con su política.
    luis = escenario.clients["luis"]
    pedida = luis.post(f"/api/v1/datasets/{escenario.dataset}/export", json={"format": "json"})
    assert pedida.status_code == 202, pedida.text
    deadline = time.monotonic() + 30
    while luis.get(f"/api/v1/exports/{pedida.json()['id']}").json()["status"] != "success":
        assert time.monotonic() < deadline
        time.sleep(0.3)
    datos = luis.get(f"/api/v1/exports/{pedida.json()['id']}/file").json()
    assert len(datos) == 200
    assert {d["provincia"] for d in datos} == {"Alicante", "Castellón"}


def test_configuracion_solo_para_quien_edita_y_validada(escenario: Escenario) -> None:
    ana = escenario.clients["ana"]
    assert ana.get(f"/api/v1/datasets/{escenario.dataset}/security").status_code == 403
    assert (
        ana.put(
            f"/api/v1/datasets/{escenario.dataset}/security", json={"row_security": False}
        ).status_code
        == 403
    )
    mala = escenario.autor.put(
        f"/api/v1/datasets/{escenario.dataset}/security",
        json={
            "row_security": True,
            "rules": [{"column": "nope", "source": "fixed", "values": ["x"]}],
        },
    )
    assert mala.status_code == 422
    assert mala.json()["error"]["code"] == "invalid_security"
    sin_valores = escenario.autor.put(
        f"/api/v1/datasets/{escenario.dataset}/security",
        json={"row_security": True, "rules": [{"column": "provincia", "source": "fixed"}]},
    )
    assert sin_valores.status_code == 422
    rol_inexistente = escenario.autor.put(
        f"/api/v1/datasets/{escenario.dataset}/security",
        json={"row_security": True, "exempt_role_ids": [999_999]},
    )
    assert rol_inexistente.status_code == 422


def test_atributos_de_usuarios_locales(client: TestClient, add_user: AddUser) -> None:
    add_user("jefa", is_superuser=True)
    login(client, "jefa", USER_PASSWORD)
    creado = client.post(
        "/api/v1/users",
        json={
            "username": "pepe",
            "display_name": "Pepe",
            "password": "Clave-Inicial-Larga-1",
            "attributes": {"provincia": ["Valencia"]},
        },
    )
    assert creado.status_code == 201, creado.text
    creado = creado.json()
    assert creado["attributes"] == {"provincia": ["Valencia"]}
    cambio = client.patch(
        f"/api/v1/users/{creado['id']}", json={"attributes": {"centro": ["C1", "C2"]}}
    ).json()
    assert cambio["attributes"] == {"centro": ["C1", "C2"]}
    malo = client.patch(f"/api/v1/users/{creado['id']}", json={"attributes": {"1x": ["a"]}})
    assert malo.status_code == 422


# --- Reglas de agregación (#22) ------------------------------------------------------------------


def test_agregacion_obligatoria_por_rol(escenario: Escenario, migrated_engine: Engine) -> None:
    e = escenario
    _configurar(
        e,
        row_security=False,
        rules=[],
        aggregation_rules=[
            {"role_id": e.roles["Comerciales"], "group_by": ["provincia"]},
            {"role_id": e.roles["Valencia"], "group_by": ["fecha"], "min_group_size": 11},
        ],
    )
    luis, ana, eva = e.clients["luis"], e.clients["ana"], e.clients["eva"]
    url = f"/api/v1/datasets/{e.dataset}"

    detalle = luis.post(f"{url}/query", json={})
    assert detalle.status_code == 403
    assert detalle.json()["error"]["code"] == "data_policy"
    assert luis.post(f"{url}/query", json={"group_by": ["fecha"]}).status_code == 403
    filtro = luis.post(
        f"{url}/query",
        json={
            "group_by": ["provincia"],
            "filters": [{"column": "importe", "op": "gt", "value": 1}],
        },
    )
    assert filtro.status_code == 403
    assert _provincias(luis, e.dataset) == {"Valencia": 100, "Alicante": 100, "Castellón": 100}
    # Descargas: la misma política.
    assert luis.post(f"{url}/export", json={"format": "csv"}).status_code == 403
    agregada = luis.post(
        f"{url}/export",
        json={"format": "json", "group_by": ["provincia"], "aggregates": [{"func": "count"}]},
    )
    assert agregada.status_code == 200
    assert len(agregada.json()) == 3

    # Tamaño mínimo: 30 fechas con 10 filas cada una -> con mínimo 11 no queda ningún grupo.
    por_fecha = ana.post(
        f"{url}/query", json={"group_by": ["fecha"], "aggregates": [{"func": "count"}]}
    )
    assert por_fecha.json()["rows"] == []
    # Con dos roles sujetos: unión de columnas y el menor tamaño mínimo (ninguno).
    assert eva.post(f"{url}/query", json={"group_by": ["fecha"]}).json()["rows"]
    assert eva.post(f"{url}/query", json={"group_by": ["provincia"]}).status_code == 200

    politica = luis.get(url).json()["policy"]
    assert politica == {
        "row_filter": False,
        "aggregation_required": True,
        "allowed_group_by": ["provincia"],
        "min_group_size": None,
    }
    # Sin reglas que le apliquen, exento o editor: sin restricción.
    assert e.clients["marta"].post(f"{url}/query", json={}).status_code == 200
    assert e.clients["jefe"].post(f"{url}/query", json={}).status_code == 200
    assert e.autor.post(f"{url}/query", json={}).status_code == 200

    config = e.autor.get(f"{url}/security").json()
    assert [a["group_by"] for a in config["aggregation_rules"]] == [["provincia"], ["fecha"]]


def test_agregacion_con_columna_desconocida(escenario: Escenario) -> None:
    respuesta = escenario.autor.put(
        f"/api/v1/datasets/{escenario.dataset}/security",
        json={"row_security": False, "aggregation_rules": [{"group_by": ["nope"]}]},
    )
    assert respuesta.status_code == 422


# --- Ver como usuario (#23) ----------------------------------------------------------------------


def test_ver_como_usuario(
    escenario: Escenario,
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
    migrated_engine: Engine,
) -> None:
    e = escenario
    _configurar(e)
    gestor_id = add_user("gestor")
    add_role("Gestores", ["users.manage"], users=[gestor_id])
    gestor = new_client()
    login(gestor, "gestor", USER_PASSWORD)
    ana_id = int(e.clients["ana"].get("/api/v1/auth/me").json()["user"]["id"])
    url = f"/api/v1/datasets/{e.dataset}"

    inicio = gestor.post("/api/v1/auth/view-as", json={"user_id": ana_id})
    assert inicio.status_code == 200, inicio.text
    assert inicio.json()["user"]["username"] == "ana"
    como_ana = {"X-View-As": str(ana_id)}
    # Sin la cabecera, el gestor no tiene acceso a la consulta; con ella, ve lo que ve ana.
    assert gestor.get(url).status_code == 404
    assert gestor.get(url, headers=como_ana).json()["policy"]["row_filter"] is True
    vista = gestor.post(
        f"{url}/query",
        json={"group_by": ["provincia"], "aggregates": [{"func": "count", "alias": "n"}]},
        headers=como_ana,
    )
    assert vista.status_code == 200, vista.text
    assert vista.json()["rows"] == [["Valencia", 100]]
    # Solo lectura: nada que modifique, ni descargas.
    escribir = gestor.put(f"{url}/security", json={"row_security": False}, headers=como_ana)
    assert escribir.status_code == 403
    assert escribir.json()["error"]["code"] == "view_as_read_only"
    assert gestor.post(f"{url}/export", json={"format": "csv"}, headers=como_ana).status_code == 403
    # Quien no gestiona usuarios no puede usarlo.
    marta = e.clients["marta"]
    assert marta.post("/api/v1/auth/view-as", json={"user_id": ana_id}).status_code == 403
    assert marta.get(url, headers=como_ana).status_code == 403
    assert gestor.get(url, headers={"X-View-As": "999999"}).status_code == 404
    # Un administrador que no es superusuario no puede ver como un superusuario.
    jefe_id = add_user("superjefe", is_superuser=True)
    assert gestor.post("/api/v1/auth/view-as", json={"user_id": jefe_id}).status_code == 403
    assert gestor.get(url, headers={"X-View-As": str(jefe_id)}).status_code == 403

    with Session(migrated_engine) as db:
        evento = db.scalars(select(AuditEvent).where(AuditEvent.action == "security.view_as")).one()
    assert (evento.username, evento.object_name) == ("gestor", "ana")
