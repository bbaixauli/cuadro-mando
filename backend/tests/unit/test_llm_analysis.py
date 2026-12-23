"""Preparación del contexto del análisis con LLM: seguridad aplicada, enmascarado y límites."""

from __future__ import annotations

import datetime as dt

import pyarrow as pa
import pyarrow.dataset as pads

from cuadro_mando.config import DatasetsSettings
from cuadro_mando.datasets.query import DataPolicy, Filter
from cuadro_mando.llm.analysis import (
    MAX_COMPONENT_ROWS,
    ColumnInfo,
    ComponentResult,
    analysis_messages,
    cell,
    dashboard_context,
    dataset_context,
    example_values,
)
from cuadro_mando.queries.params import ColumnType

COLUMNS = [
    ColumnInfo("provincia", ColumnType.STRING, "Provincia"),
    ColumnInfo("fecha", ColumnType.DATE),
    ColumnInfo("importe", ColumnType.NUMBER, "Importe"),
    ColumnInfo("dni", ColumnType.STRING, "DNI"),
]
SETTINGS = DatasetsSettings()


def _source(rows: int = 5) -> pads.Dataset:
    provincias = ["Valencia", "Valencia", "Alicante", "Alicante", "Castellón"]
    return pads.dataset(
        pa.table(
            {
                "provincia": [provincias[i % 5] for i in range(rows)],
                "fecha": [dt.date(2026, 3, 1) + dt.timedelta(days=i) for i in range(rows)],
                "importe": [float(10 * (i + 1)) for i in range(rows)],
                "dni": [f"DNI-{i:04d}X" for i in range(rows)],
            }
        )
    )


def test_perfil_completo_sin_columnas_enmascaradas() -> None:
    contexto = dataset_context("Ventas", COLUMNS, _source(), SETTINGS, DataPolicy(), {"dni"})
    assert contexto.rows == 5
    assert contexto.columns == ["provincia", "fecha", "importe"]
    assert contexto.masked == ["dni"]
    assert contexto.sample_rows == 5
    texto = contexto.text
    assert "Filas visibles para el usuario: 5." in texto
    assert "Columnas enmascaradas (no se envían): dni." in texto
    assert "- importe «Importe» (number): suma 150, media 30, mín. 10, máx. 50" in texto
    assert "- fecha (date): mín. 2026-03-01, máx. 2026-03-05, valores distintos 5" in texto
    assert "- provincia «Provincia»: Alicante (2), Valencia (2), Castellón (1)" in texto
    assert "| provincia | fecha | importe |" in texto
    assert "DNI-" not in texto
    assert contexto.summary() == {
        "rows": 5,
        "columns": 3,
        "masked": ["dni"],
        "sample_rows": 5,
        "truncated": False,
    }


def test_seguridad_de_fila_aplicada() -> None:
    politica = DataPolicy(row_filter=[[Filter(column="provincia", value="Valencia")]])
    contexto = dataset_context("Ventas", COLUMNS, _source(), SETTINGS, politica, set())
    assert contexto.rows == 2
    assert "suma 30" in contexto.text
    assert "Alicante" not in contexto.text
    assert "Castellón" not in contexto.text


def test_agregacion_obligatoria_sin_minimos_ni_muestra() -> None:
    politica = DataPolicy(
        require_aggregation=True, allowed_group_by=frozenset({"provincia"}), min_group_size=2
    )
    contexto = dataset_context("Ventas", COLUMNS, _source(), SETTINGS, politica, set())
    texto = contexto.text
    assert contexto.sample_rows == 0
    assert "solo permite datos agregados (grupos de al menos 2 filas)" in texto
    assert "- importe «Importe» (number): suma 150, media 30" in texto
    assert "mín." not in texto
    assert "máx." not in texto
    assert "## Muestra" not in texto
    # Solo valores frecuentes de columnas por las que se puede agrupar y de grupos suficientes.
    assert "- provincia «Provincia»: Alicante (2), Valencia (2)" in texto
    assert "Castellón" not in texto
    assert "DNI-" not in texto
    assert "Sin muestra de filas" in " ".join(contexto.notes)


def test_muestra_acotada_y_recorte() -> None:
    contexto = dataset_context("Ventas", COLUMNS, _source(500), SETTINGS, DataPolicy(), set())
    assert contexto.rows == 500
    assert contexto.sample_rows == 20

    largas = pads.dataset(pa.table({"nota": ["x" * 500 + str(i) for i in range(40)]}))
    contexto = dataset_context(
        "Notas", [ColumnInfo("nota", ColumnType.STRING)], largas, SETTINGS, DataPolicy(), set()
    )
    assert "x" * 79 + "…" in contexto.text
    assert "x" * 81 not in contexto.text

    muchas = pads.dataset(pa.table({f"c{i}": ["y" * 70] * 30 for i in range(60)}))
    contexto = dataset_context(
        "Ancho",
        [ColumnInfo(f"c{i}", ColumnType.STRING) for i in range(60)],
        muchas,
        SETTINGS,
        DataPolicy(),
        set(),
    )
    assert contexto.truncated
    assert len(contexto.text) <= 30_000 + 20


def test_valores_como_texto() -> None:
    assert cell(None) == "∅"
    assert cell(1 / 3) == "0.333333"
    assert cell("a|b\nc") == "a/b c"
    assert cell(dt.date(2026, 1, 2)) == "2026-01-02"


def test_contexto_de_cuadro() -> None:
    filas = [[f"P{i}", i] for i in range(80)]
    contexto = dashboard_context(
        "Comercial",
        ['Periodo: {"preset": "this_year"}'],
        [ComponentResult("Por provincia", "bar", ["Provincia", "Importe"], filas, ["dni"])],
        ["Nóminas"],
        ["Datos de marzo"],
    )
    texto = contexto.text
    assert "Filtros aplicados: Periodo:" in texto
    assert "Componentes no incluidos (sus datos no se pueden enviar al LLM): Nóminas." in texto
    assert "## Notas del cuadro\nDatos de marzo" in texto
    assert f"Primeras {MAX_COMPONENT_ROWS} de 80 filas." in texto
    assert "| P49 | 49 |" in texto
    assert "P50" not in texto
    assert contexto.rows == MAX_COMPONENT_ROWS
    assert contexto.masked == ["dni"]


def test_mensajes() -> None:
    contexto = dataset_context("Ventas", COLUMNS, _source(), SETTINGS, DataPolicy(), set())
    sistema, usuario = analysis_messages(contexto, None)
    assert "No inventes cifras" in sistema.content
    assert usuario.content.endswith("Pregunta: Haz un análisis general de estos datos.")
    _, concreta = analysis_messages(contexto, "  ¿Qué provincia vende más?  ")
    assert concreta.content.endswith("Pregunta: ¿Qué provincia vende más?")


def test_valores_de_ejemplo_con_la_seguridad_del_usuario() -> None:
    fuente = _source(20)
    ejemplos = example_values(fuente, COLUMNS, SETTINGS, DataPolicy(), {"dni"}, 2)
    assert set(ejemplos) == {"provincia"}  # dni enmascarado; números y fechas no
    assert len(ejemplos["provincia"]) == 2
    assert example_values(fuente, COLUMNS, SETTINGS, DataPolicy(), set(), 0) == {}

    # Con agregación obligatoria: solo columnas agrupables y grupos de tamaño suficiente.
    agregado = DataPolicy(
        require_aggregation=True, allowed_group_by=frozenset({"provincia"}), min_group_size=5
    )
    ejemplos = example_values(fuente, COLUMNS, SETTINGS, agregado, set(), 5)
    assert set(ejemplos) == {"provincia"}
    assert sorted(ejemplos["provincia"]) == ["Alicante", "Valencia"]  # Castellón: 4 filas
    pequenos = DataPolicy(require_aggregation=True, min_group_size=10)
    assert example_values(fuente, COLUMNS, SETTINGS, pequenos, {"dni"}, 5) == {}


def test_limites_configurables_del_contexto() -> None:
    contexto = dataset_context(
        "Ventas", COLUMNS, _source(40), SETTINGS, DataPolicy(), set(), sample_rows=30
    )
    assert contexto.sample_rows == 30
    recortado = dataset_context(
        "Ventas", COLUMNS, _source(40), SETTINGS, DataPolicy(), set(), max_chars=1000
    )
    assert recortado.truncated
    assert len(recortado.text) <= 1000 + len("\n…(recortado)")
    componente = ComponentResult("T", "table", ["n"], [[i] for i in range(10)])
    cuadro = dashboard_context("C", [], [componente], [], [], max_rows=4)
    assert cuadro.rows == 4
    assert "Primeras 4 de 10 filas." in cuadro.text
