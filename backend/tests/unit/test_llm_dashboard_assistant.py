"""Asistente de cuadros con un LLM simulado: contexto, normalización y validación."""

from __future__ import annotations

import json
from typing import Any

from cuadro_mando.llm.client import Message
from cuadro_mando.llm.dashboard_assistant import (
    DatasetColumnInfo,
    DatasetInfo,
    check_reply,
    dashboard_messages,
    repair_messages,
    system_prompt,
)

VENTAS = DatasetInfo(
    3,
    "Ventas",
    [
        DatasetColumnInfo("fecha", "date", "Fecha"),
        DatasetColumnInfo("provincia", "string", "Provincia"),
        DatasetColumnInfo("importe", "decimal"),
    ],
)


def _reply(spec: dict[str, Any], **extra: Any) -> str:
    return json.dumps(
        {
            "name": "Ventas",
            "description": "Resumen de ventas.",
            "explanation": "KPI y evolución.",
            "spec": spec,
            **extra,
        }
    )


def _kpi(id_: str = "total", **data: Any) -> dict[str, Any]:
    return {
        "id": id_,
        "type": "kpi",
        "title": "Importe",
        "position": {"x": 0, "y": 0, "w": 3, "h": 2},
        "data": {"dataset_id": 3, "measures": [{"func": "sum", "column": "importe"}], **data},
    }


def test_contexto_y_formato() -> None:
    sistema, usuario = dashboard_messages([VENTAS], " Ventas por provincia ")
    assert sistema.content == system_prompt()
    for texto in ("kpi|line|bar|area|pie|table|pivot|text", "last_n_days", "x + w <= 12"):
        assert texto in sistema.content
    assert usuario.content == (
        "Datasets disponibles:\n\n"
        "Dataset 3: Ventas\n"
        "  fecha (date) — Fecha\n"
        "  provincia (string) — Provincia\n"
        "  importe (decimal)\n\n"
        "Descripción del cuadro: Ventas por provincia"
    )


def test_propuesta_valida() -> None:
    spec = {
        "components": [
            _kpi(),
            {
                "id": "evolucion",
                "type": "line",
                "title": "Evolución",
                "position": {"x": 0, "y": 2, "w": 6, "h": 4},
                "data": {
                    "dataset_id": 3,
                    "dimensions": ["fecha"],
                    "measures": [{"func": "sum", "column": "importe"}],
                },
            },
        ],
        "filters": [
            {
                "id": "periodo",
                "label": "Periodo",
                "type": "date_range",
                "targets": [{"component_id": "evolucion", "column": "fecha"}],
                "default": {"preset": "last_n_days", "n": 30},
            }
        ],
    }
    propuesta = check_reply("Claro:\n```json\n" + _reply(spec) + "\n```", [VENTAS])
    assert propuesta.valid
    assert propuesta.name == "Ventas"
    assert propuesta.explanation == "KPI y evolución."
    assert propuesta.spec is not None
    assert [c.id for c in propuesta.spec.components] == ["total", "evolucion"]


def test_normaliza_ids_y_rejilla() -> None:
    a = _kpi("Total ventas!")
    a["position"] = {"x": 10, "y": 0, "w": 4, "h": 2}
    b = _kpi("Total ventas!")
    b["position"] = {"x": 0, "y": 0, "w": 20, "h": 2}
    spec = {
        "version": 7,
        "components": [a, b],
        "filters": [
            {
                "id": "p",
                "label": "Periodo",
                "type": "date_range",
                "targets": [{"component_id": "Total ventas!", "column": "fecha"}],
            }
        ],
    }
    propuesta = check_reply(_reply(spec), [VENTAS])
    assert propuesta.spec is not None, propuesta.issues
    primero, segundo = propuesta.spec.components
    assert (primero.id, segundo.id) == ("Total_ventas", "Total_ventas_2")
    assert (primero.position.x, primero.position.w) == (8, 4)
    assert (segundo.position.x, segundo.position.w) == (0, 12)
    assert propuesta.spec.filters[0].targets[0].component_id == "Total_ventas"
    assert propuesta.spec.version == 1


def test_errores_de_especificacion() -> None:
    tarta = {
        "id": "reparto",
        "type": "pie",
        "data": {
            "dataset_id": 3,
            "dimensions": ["provincia", "fecha"],
            "measures": [{"func": "count"}],
        },
    }
    propuesta = check_reply(_reply({"components": [tarta]}), [VENTAS])
    assert propuesta.spec is None
    assert propuesta.issues == [
        "components.0: La tarta «reparto» necesita exactamente una dimensión"
    ]

    assert check_reply("No sé.", [VENTAS]).issues == ["La respuesta no es un objeto JSON"]
    assert check_reply(json.dumps({"name": "x"}), [VENTAS]).issues == ["Falta el objeto «spec»"]
    assert check_reply(_reply({"components": []}), [VENTAS]).issues == [
        "El cuadro no tiene componentes"
    ]


def test_errores_de_columnas() -> None:
    spec = {
        "components": [
            _kpi("a", dimensions=["mes"]),
            {
                "id": "b",
                "type": "bar",
                "data": {
                    "dataset_id": 3,
                    "dimensions": ["provincia"],
                    "measures": [{"func": "avg", "column": "provincia"}],
                },
            },
            {"id": "c", "type": "table", "data": {"dataset_id": 99}},
        ],
        "filters": [
            {
                "id": "zona",
                "label": "Zona",
                "type": "values",
                "targets": [{"component_id": "b", "column": "zona"}],
                "source": {"dataset_id": 3, "column": "zona"},
            }
        ],
    }
    propuesta = check_reply(_reply(spec), [VENTAS])
    assert propuesta.spec is not None
    assert not propuesta.valid
    assert propuesta.issues == [
        "a: el dataset 3 no tiene la columna «mes»",
        "b: avg necesita una columna numérica y «provincia» es string",
        "c: el dataset 99 no está disponible",
        "Filtro zona: el dataset 3 no tiene la columna «zona»",
        "Filtro zona: el dataset 3 no tiene la columna «zona»",
    ]


def test_mensajes_de_correccion() -> None:
    previos = [Message("system", "s"), Message("user", "u")]
    mensajes = repair_messages(previos, "{...}", ["a: falta x", "b: sobra y"])
    assert [m.role for m in mensajes] == ["system", "user", "assistant", "user"]
    assert mensajes[2].content == "{...}"
    assert "- a: falta x\n- b: sobra y" in mensajes[3].content
