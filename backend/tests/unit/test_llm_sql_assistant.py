"""Asistente de consultas con un LLM simulado: contexto, respuesta y validación."""

from __future__ import annotations

import json

import pytest

from cuadro_mando.db.models import ServerEngine
from cuadro_mando.llm.client import LlmError
from cuadro_mando.llm.sql_assistant import (
    SchemaColumn,
    SchemaTable,
    check_proposal,
    describe_schema,
    examples_from_sample,
    parse_reply,
    referenced_tables,
    sample_query,
    sql_messages,
)

PEDIDOS = SchemaTable(
    "ventas",
    "pedidos",
    comment="Pedidos de clientes",
    columns=[
        SchemaColumn("id", "bigint", nullable=False),
        SchemaColumn("cliente_id", "bigint"),
        SchemaColumn("importe", "numeric(12,2)"),
        SchemaColumn("fecha", "date"),
    ],
)
CLIENTES = SchemaTable(
    "ventas",
    "clientes",
    kind="view",
    columns=[SchemaColumn("id", "bigint", nullable=False), SchemaColumn("provincia", "text")],
)


def test_contexto_solo_estructura() -> None:
    contexto = describe_schema([PEDIDOS, CLIENTES])
    assert contexto.truncated is False
    assert contexto.text == (
        "ventas.pedidos (tabla) -- Pedidos de clientes\n"
        "  id bigint NOT NULL\n"
        "  cliente_id bigint\n"
        "  importe numeric(12,2)\n"
        "  fecha date\n"
        "\n"
        "ventas.clientes (vista)\n"
        "  id bigint NOT NULL\n"
        "  provincia text"
    )


def test_contexto_recortado() -> None:
    contexto = describe_schema([PEDIDOS, CLIENTES], max_chars=150)
    assert contexto.truncated is True
    assert "ventas.pedidos" in contexto.text
    assert "ventas.clientes" not in contexto.text

    ancha = SchemaTable("s", "ancha", columns=[SchemaColumn(f"c{i}", "int") for i in range(305)])
    contexto = describe_schema([ancha])
    assert contexto.truncated is True
    assert "… y 5 columnas más" in contexto.text


def test_mensajes() -> None:
    contexto = describe_schema([PEDIDOS])
    sistema, usuario = sql_messages(
        ServerEngine.ORACLE,
        contexto,
        "  Importe por mes  ",
        current_sql="SELECT 1 FROM dual",
        parameters=["desde", "hasta"],
    )
    assert sistema.role == "system"
    assert "Oracle" in sistema.content
    assert "UNA sola sentencia SELECT" in sistema.content
    assert "desde, hasta" in sistema.content
    assert '{"sql"' in sistema.content
    assert usuario.content.startswith("Esquema disponible:\n\nventas.pedidos")
    assert (
        "Consulta actual (modifícala según la petición):\n\nSELECT 1 FROM dual" in usuario.content
    )
    assert usuario.content.endswith("Petición: Importe por mes")

    _, sin_sql = sql_messages(ServerEngine.POSTGRESQL, contexto, "Pedidos")
    assert "Consulta actual" not in sin_sql.content


@pytest.mark.parametrize(
    "respuesta",
    [
        json.dumps({"sql": " SELECT 1 ", "explanation": " Uno. "}),
        "Aquí tienes:\n```json\n"
        + json.dumps({"sql": "SELECT 1", "explanation": "Uno."})
        + "\n```",
        "```sql\nSELECT 1\n```\nUno.",
    ],
)
def test_lee_la_respuesta(respuesta: str) -> None:
    assert parse_reply(respuesta) == ("SELECT 1", "Uno.")


def test_respuesta_sin_explicacion_o_sin_sql() -> None:
    assert parse_reply("select 1") == ("select 1", "")
    assert parse_reply(json.dumps({"sql": "SELECT 2"})) == ("SELECT 2", "")
    with pytest.raises(LlmError, match="no ha devuelto"):
        parse_reply("Lo siento, no puedo ayudarte con eso.")


def test_tablas_usadas_sin_cte() -> None:
    sql = """
        WITH mensual AS (SELECT cliente_id, sum(importe) AS total FROM ventas.pedidos GROUP BY 1)
        SELECT c.provincia, m.total FROM mensual m JOIN clientes c ON c.id = m.cliente_id
    """
    assert referenced_tables(sql, ServerEngine.POSTGRESQL) == {"ventas.pedidos", "clientes"}
    assert referenced_tables("esto no es SQL (", ServerEngine.POSTGRESQL) == set()


def test_valida_la_propuesta() -> None:
    buena = check_proposal(
        "SELECT p.fecha, sum(p.importe) AS total FROM ventas.pedidos p "
        "WHERE p.fecha >= :desde GROUP BY p.fecha",
        "Total por día.",
        ServerEngine.POSTGRESQL,
        [PEDIDOS],
    )
    assert buena.valid
    assert buena.placeholders == ["desde"]
    assert buena.unknown_tables == []

    ajena = check_proposal(
        "SELECT * FROM rrhh.nominas", "", ServerEngine.POSTGRESQL, [PEDIDOS, CLIENTES]
    )
    assert ajena.valid
    assert ajena.unknown_tables == ["rrhh.nominas"]

    peligrosa = check_proposal("DELETE FROM ventas.pedidos", "", ServerEngine.POSTGRESQL, [PEDIDOS])
    assert not peligrosa.valid
    assert peligrosa.errors


@pytest.mark.parametrize(
    ("engine", "sql"),
    [
        (ServerEngine.POSTGRESQL, 'SELECT * FROM "Ventas"."Pedidos del año"'),
        (ServerEngine.ORACLE, 'SELECT * FROM "Ventas"."Pedidos del año"'),
        (ServerEngine.MYSQL, "SELECT * FROM `Ventas`.`Pedidos del año`"),
    ],
)
def test_muestra_con_identificadores_entrecomillados(engine: ServerEngine, sql: str) -> None:
    assert sample_query(SchemaTable("Ventas", "Pedidos del año"), engine) == sql


def test_valores_de_ejemplo_de_una_muestra() -> None:
    filas = [
        [1, "Valencia", True, "x" * 41],
        [2, "Valencia", False, None],
        [3, " Alicante\n", True, ""],
        [4, "Castellón", None, "corto"],
    ]
    ejemplos = examples_from_sample(["ID", "Provincia", "Activo", "Nota"], filas, 2)
    assert ejemplos == {
        "provincia": ("Valencia", "Alicante"),
        "activo": ("True", "False"),
        "nota": ("corto",),
    }

    tabla = SchemaTable(
        "ventas", "pedidos", columns=[SchemaColumn("provincia", "text", examples=("Valencia",))]
    )
    assert "provincia text -- ejemplos: Valencia" in describe_schema([tabla]).text
