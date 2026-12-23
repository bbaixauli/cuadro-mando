"""Asistente de consultas contra una fuente PostgreSQL real y un LLM simulado."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.config import LlmDataPolicy, Settings
from cuadro_mando.db.models import AuditEvent
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_connections import _connection
from tests.integration.api.test_llm import llm_settings
from tests.integration.connectors.test_query import _params, _run
from tests.support.containers import DbParams
from tests.support.fake_llm import FakeLlm, completion, fake_llm

AddUser = Callable[..., int]
AddRole = Callable[..., int]


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def settings(internal_db: DbParams, redis_url: str, tmp_path: Path, llm: FakeLlm) -> Settings:
    return llm_settings(internal_db, redis_url, tmp_path, llm)


@pytest.fixture
def fuente(postgres_db: DbParams) -> Iterator[DbParams]:
    params = _params(postgres_db)
    _run(
        params,
        "DROP SCHEMA IF EXISTS asistente CASCADE",
        "CREATE SCHEMA asistente",
        "CREATE TABLE asistente.pedidos (id int8 NOT NULL, provincia text, importe numeric)",
        "COMMENT ON TABLE asistente.pedidos IS 'Pedidos de venta'",
        "INSERT INTO asistente.pedidos VALUES (1, 'Valencia', 100), (2, 'Alicante', 50)",
        "CREATE TABLE asistente.nominas (id int8, salario numeric)",
    )
    yield postgres_db
    _run(params, "DROP SCHEMA asistente CASCADE")


@pytest.fixture
def autor(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    usuario = add_user("autor")
    add_role("Autores", ["queries.create", "connections.manage"], users=[usuario])
    login(client, "autor", USER_PASSWORD)
    return client


def _propuesta(sql: str, explicacion: str = "Total por provincia.") -> dict[str, str]:
    return completion(json.dumps({"sql": sql, "explanation": explicacion}), model="sql-coder")


def test_propone_sql_con_el_esquema_y_sin_datos(
    autor: TestClient, fuente: DbParams, llm: FakeLlm, migrated_engine: Engine
) -> None:
    conexion = _connection(autor, fuente, default_schema="asistente")
    llm.reply(
        _propuesta(
            "SELECT provincia, sum(importe) AS total FROM asistente.pedidos "
            "WHERE importe >= :minimo GROUP BY provincia"
        )
    )
    respuesta = autor.post(
        "/api/v1/assistant/sql",
        json={
            "connection_id": conexion["id"],
            "prompt": "Importe total por provincia a partir de un mínimo",
            "tables": [{"schema_name": "asistente", "name": "PEDIDOS"}],
            "parameters": ["minimo"],
        },
    )
    assert respuesta.status_code == 200, respuesta.text
    body = respuesta.json()
    assert body["valid"] is True
    assert body["placeholders"] == ["minimo"]
    assert body["unknown_tables"] == []
    assert body["explanation"] == "Total por provincia."
    assert body["model"] == "sql-coder"

    # Al LLM le llega la estructura de la tabla elegida, ni datos ni otras tablas.
    peticion = llm.last.body
    assert peticion["model"] == "sql-coder"
    assert peticion["response_format"] == {"type": "json_object"}
    assert peticion["user"] == "autor"
    sistema, usuario = (m["content"] for m in peticion["messages"])
    assert "PostgreSQL" in sistema
    assert "minimo" in sistema
    assert "asistente.pedidos (tabla) -- Pedidos de venta" in usuario
    assert "importe numeric" in usuario
    assert "Valencia" not in usuario
    assert "nominas" not in usuario

    # Nada se ha guardado ni ejecutado; queda una petición al LLM auditada.
    assert autor.get("/api/v1/queries").json() == []
    with Session(migrated_engine) as db:
        evento = db.scalars(select(AuditEvent).where(AuditEvent.action == "llm.request")).one()
    assert evento.object_type == "connection"
    assert evento.object_id == str(conexion["id"])
    assert evento.detail is not None
    assert evento.detail["use_case"] == "sql"
    assert evento.detail["tables"] == 1


def test_senala_sql_invalido_y_tablas_ajenas(
    autor: TestClient, fuente: DbParams, llm: FakeLlm
) -> None:
    conexion = _connection(autor, fuente, default_schema="asistente")
    peticion = {
        "connection_id": conexion["id"],
        "prompt": "Borra los pedidos",
        "tables": [{"schema_name": "asistente", "name": "pedidos"}],
        "current_sql": "SELECT * FROM asistente.pedidos",
    }
    llm.reply(_propuesta("DELETE FROM asistente.pedidos", "Borra todo."))
    borrado = autor.post("/api/v1/assistant/sql", json=peticion).json()
    assert borrado["valid"] is False
    assert borrado["errors"][0]["message"].startswith("Solo se admiten consultas SELECT")
    assert "Consulta actual" in llm.last.body["messages"][1]["content"]

    llm.reply(_propuesta("SELECT * FROM asistente.nominas"))
    ajena = autor.post("/api/v1/assistant/sql", json=peticion).json()
    assert ajena["valid"] is True
    assert ajena["unknown_tables"] == ["asistente.nominas"]

    llm.reply(completion("No sé hacer eso."))
    sin_sql = autor.post("/api/v1/assistant/sql", json=peticion)
    assert sin_sql.status_code == 502
    assert sin_sql.json()["error"]["code"] == "llm_error"


def test_errores_y_permisos(
    autor: TestClient,
    fuente: DbParams,
    llm: FakeLlm,
    add_user: AddUser,
    settings: Settings,
) -> None:
    conexion = _connection(autor, fuente, default_schema="asistente")
    peticion = {
        "connection_id": conexion["id"],
        "prompt": "Pedidos",
        "tables": [{"schema_name": "asistente", "name": "no_existe"}],
    }
    desconocida = autor.post("/api/v1/assistant/sql", json=peticion)
    assert desconocida.status_code == 422
    assert desconocida.json()["error"]["code"] == "unknown_table"

    settings.llm.model_sql = None
    settings.llm.model = None
    peticion["tables"] = [{"schema_name": "asistente", "name": "pedidos"}]
    apagado = autor.post("/api/v1/assistant/sql", json=peticion)
    assert apagado.status_code == 503
    assert llm.requests == []

    add_user("lector")
    login(autor, "lector", USER_PASSWORD)  # el mismo cliente, con otra sesión
    assert autor.post("/api/v1/assistant/sql", json=peticion).status_code == 403


def test_modo_local_envia_valores_de_ejemplo(  # noqa: PLR0917 (fixtures)
    autor: TestClient,
    fuente: DbParams,
    llm: FakeLlm,
    settings: Settings,
    add_user: AddUser,
    add_role: AddRole,
) -> None:
    conexion = _connection(autor, fuente, default_schema="asistente")
    peticion = {
        "connection_id": conexion["id"],
        "prompt": "Pedidos por provincia",
        "tables": [{"schema_name": "asistente", "name": "pedidos"}],
    }
    settings.llm.data_policy = LlmDataPolicy.LOCAL
    settings.llm.example_values = 1

    llm.reply(_propuesta("SELECT provincia FROM asistente.pedidos"))
    body = autor.post("/api/v1/assistant/sql", json=peticion).json()
    assert body["example_tables"] == 1
    usuario = llm.last.body["messages"][1]["content"]
    assert "provincia text -- ejemplos: Valencia" in usuario
    assert "Alicante" not in usuario  # un solo valor por columna
    assert "100" not in usuario  # solo texto: ni importes ni identificadores

    # Quien solo gestiona conexiones no puede leer datos de la fuente: sin ejemplos.
    add_role("Integración", ["connections.manage"], users=[add_user("integra")])
    login(autor, "integra", USER_PASSWORD)
    llm.reply(_propuesta("SELECT provincia FROM asistente.pedidos"))
    assert autor.post("/api/v1/assistant/sql", json=peticion).json()["example_tables"] == 0
    assert "Valencia" not in llm.last.body["messages"][1]["content"]

    # En modo estricto nunca, aunque se configure el número de ejemplos.
    settings.llm.data_policy = LlmDataPolicy.STRICT
    login(autor, "autor", USER_PASSWORD)
    llm.reply(_propuesta("SELECT provincia FROM asistente.pedidos"))
    assert autor.post("/api/v1/assistant/sql", json=peticion).json()["example_tables"] == 0
    assert "Valencia" not in llm.last.body["messages"][1]["content"]
