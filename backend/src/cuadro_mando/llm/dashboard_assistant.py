"""Asistente de cuadros de mando: de una descripción a una especificación de cuadro.

Al LLM se envían los datasets elegidos con sus **columnas** (nombre, tipo y etiqueta). Con la
política de datos ``local`` se añaden unos pocos valores de ejemplo por columna de texto,
calculados con la seguridad del usuario; con ``strict``, nunca datos.
La propuesta se valida contra la especificación (``DashboardSpec``, que es lo que publica
el JSON Schema) y contra las columnas reales; si falla, se le devuelven los errores una vez para
que la corrija. El cuadro no se crea aquí: se abre en el editor para revisarlo.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from cuadro_mando.dashboards.data import DatePreset
from cuadro_mando.dashboards.spec import (
    GRID_COLUMNS,
    MAX_COMPONENTS,
    ComponentType,
    DashboardSpec,
    FilterType,
)
from cuadro_mando.datasets.query import AggregateFunc, FilterOp
from cuadro_mando.llm.client import Message
from cuadro_mando.llm.replies import json_object
from cuadro_mando.queries.params import ColumnType

MAX_ISSUES = 20
_NUMERIC = {ColumnType.INTEGER, ColumnType.NUMBER, ColumnType.DECIMAL}
_NUMERIC_FUNCS = {AggregateFunc.SUM, AggregateFunc.AVG}
_ID = re.compile(r"[^A-Za-z0-9_-]+")

_SYSTEM = """\
Diseñas cuadros de mando claros para una aplicación de explotación de datos. A partir de una \
descripción y de los datasets disponibles propones la especificación JSON del cuadro.

Formato de la especificación (version 1):
{{"version": 1, "components": [...], "filters": [...]}}

Componente:
{{"id": "<letras, números, _ o ->", "type": "<{types}>", "title": "<título>",
 "position": {{"x": 0-11, "y": fila, "w": 1-12, "h": filas}},
 "data": {{"dataset_id": <id>, "dimensions": ["<columna>"...],
          "measures": [{{"func": "<{funcs}>", "column": "<columna>", "label": "<etiqueta>"}}],
          "columns": ["<columna>"...], "filters": [{{"column": "<columna>", "op": "<{ops}>",
          "value": <valor>}}], "sort": [{{"column": "<dimensión o m0, m1…>", "desc": true}}],
          "limit": <filas>}},
 "options": {{...}}}}

Reglas de cada tipo:
- kpi: 1 medida y como mucho 1 dimensión de fecha (para la tendencia). w 3, h 2.
- line, area: 1 dimensión de eje (normalmente fecha) y opcionalmente 1 de serie; 1 o más medidas.
- bar: igual; options {{"horizontal": true}} para rankings, {{"stacked": true}} para apilar.
- pie: exactamente 1 dimensión y 1 medida; pocas categorías; options {{"donut": true}}.
- table: "columns" (sin medidas) para un listado, o dimensiones y medidas para un resumen.
- pivot: 2 o más dimensiones (filas y columnas) y medidas.
- text: sin "data"; "text" en Markdown para notas o un título de sección.
- "count" sin "column" cuenta filas; "sum" y "avg" solo con columnas numéricas.
- La rejilla tiene {grid} columnas: x + w <= {grid}. Los componentes no se solapan; las filas \
de KPI arriba, los gráficos de w 6 debajo y las tablas al final.

Filtro global:
{{"id": "<id>", "label": "<etiqueta>", "type": "<{filter_types}>",
 "targets": [{{"component_id": "<id>", "column": "<columna del dataset de ese componente>"}}],
 "source": {{"dataset_id": <id>, "column": "<columna>"}},
 "default": <valor inicial>}}
- date_range sobre columnas de fecha; default {{"preset": "<{presets}>", "n": 30}} (n solo con \
last_n_days).
- values sobre columnas de texto: "source" indica de dónde salen las opciones; default [].
- number_range sobre columnas numéricas; default {{}}.
- Cada filtro apunta a todos los componentes con datos que tengan esa columna.

Usa solo los datasets y columnas indicados, exactamente con su nombre. Entre 3 y {max_suggested} \
componentes salvo que se pida otra cosa.

Responde SOLO con un objeto JSON:
{{"name": "<nombre corto del cuadro>", "description": "<una frase>",
 "explanation": "<en español: qué muestra cada parte y qué supuestos has hecho>",
 "spec": {{...}}}}"""

_REPAIR = """\
La especificación tiene estos problemas:
{issues}

Corrígelos y responde de nuevo SOLO con el objeto JSON completo (name, description, \
explanation y spec)."""


@dataclass(frozen=True, slots=True)
class DatasetColumnInfo:
    name: str
    type: str
    label: str | None = None
    examples: list[str] = field(default_factory=list)
    """Valores de ejemplo (solo con la política de datos ``local``)."""


@dataclass(frozen=True, slots=True)
class DatasetInfo:
    id: int
    name: str
    columns: list[DatasetColumnInfo] = field(default_factory=list)

    def column(self, name: str) -> DatasetColumnInfo | None:
        return next((c for c in self.columns if c.name == name), None)


@dataclass(slots=True)
class DashboardProposal:
    name: str
    description: str
    explanation: str
    spec: DashboardSpec | None
    issues: list[str]

    @property
    def valid(self) -> bool:
        return self.spec is not None and not self.issues


def _values(enum: Any) -> str:
    return "|".join(str(v) for v in enum)


def system_prompt() -> str:
    return _SYSTEM.format(
        types=_values(ComponentType),
        funcs=_values(AggregateFunc),
        ops=_values(FilterOp),
        filter_types=_values(FilterType),
        presets=_values(DatePreset),
        grid=GRID_COLUMNS,
        max_suggested=12,
    )


def describe_datasets(datasets: list[DatasetInfo]) -> str:
    blocks = []
    for dataset in datasets:
        lines = [f"Dataset {dataset.id}: {dataset.name}"]
        lines.extend(
            f"  {c.name} ({c.type})"
            + (f" — {c.label}" if c.label else "")
            + (f"; ejemplos: {', '.join(c.examples)}" if c.examples else "")
            for c in dataset.columns
        )
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def dashboard_messages(datasets: list[DatasetInfo], prompt: str) -> list[Message]:
    return [
        Message("system", system_prompt()),
        Message(
            "user",
            f"Datasets disponibles:\n\n{describe_datasets(datasets)}\n\n"
            f"Descripción del cuadro: {prompt.strip()}",
        ),
    ]


def repair_messages(previous: list[Message], reply: str, issues: list[str]) -> list[Message]:
    """La conversación con la respuesta anterior y los problemas que hay que corregir."""
    listed = "\n".join(f"- {issue}" for issue in issues[:MAX_ISSUES])
    return [
        *previous,
        Message("assistant", reply),
        Message("user", _REPAIR.format(issues=listed)),
    ]


def _normalize(spec: dict[str, Any]) -> dict[str, Any]:
    """Arreglos mecánicos antes de validar: versión, ids válidos y únicos, rejilla."""
    spec = {**spec, "version": 1}
    seen: set[str] = set()
    renamed: dict[str, str] = {}
    components = spec.get("components")
    if isinstance(components, list):
        for index, component in enumerate(components[:MAX_COMPONENTS]):
            if not isinstance(component, dict):
                continue
            original = str(component.get("id") or f"c{index + 1}")
            new = _ID.sub("_", original).strip("_-")[:40] or f"c{index + 1}"
            while new in seen:
                new = f"{new[:36]}_{index + 1}"
            seen.add(new)
            renamed.setdefault(original, new)
            component["id"] = new
            position = component.get("position")
            if isinstance(position, dict):
                w = position.get("w")
                if isinstance(w, int):
                    position["w"] = min(max(w, 1), GRID_COLUMNS)
                    x = position.get("x")
                    if isinstance(x, int):
                        position["x"] = min(max(x, 0), GRID_COLUMNS - position["w"])
        spec["components"] = components[:MAX_COMPONENTS]
    filters = spec.get("filters")
    if isinstance(filters, list):
        for f in filters:
            for target in f.get("targets", []) if isinstance(f, dict) else []:
                if isinstance(target, dict) and target.get("component_id") in renamed:
                    target["component_id"] = renamed[target["component_id"]]
    return spec


def _validation_issues(error: ValidationError) -> list[str]:
    issues = []
    for item in error.errors()[:MAX_ISSUES]:
        where = ".".join(str(p) for p in item["loc"])
        message = item["msg"].removeprefix("Value error, ")
        issues.append(f"{where}: {message}" if where else message)
    return issues


def _component_issues(spec: DashboardSpec, datasets: dict[int, DatasetInfo]) -> list[str]:
    """Columnas y datasets que existen, y funciones numéricas sobre columnas numéricas."""
    issues = []
    for component in spec.components:
        if component.data is None:
            continue
        name = component.id
        dataset = datasets.get(component.data.dataset_id)
        if dataset is None:
            issues.append(f"{name}: el dataset {component.data.dataset_id} no está disponible")
            continue
        used = [
            *component.data.dimensions,
            *component.data.columns,
            *(f.column for f in component.data.filters),
        ]
        issues.extend(
            f"{name}: el dataset {dataset.id} no tiene la columna «{column}»"
            for column in dict.fromkeys(used)
            if dataset.column(column) is None
        )
        for measure in component.data.measures:
            if measure.column is None:
                continue
            column = dataset.column(measure.column)
            if column is None:
                issues.append(
                    f"{name}: el dataset {dataset.id} no tiene la columna «{measure.column}»"
                )
            elif measure.func in _NUMERIC_FUNCS and column.type not in _NUMERIC:
                issues.append(
                    f"{name}: {measure.func} necesita una columna numérica y «{column.name}» "
                    f"es {column.type}"
                )
    return issues


def _filter_issues(spec: DashboardSpec, datasets: dict[int, DatasetInfo]) -> list[str]:
    issues = []
    by_id = {c.id: c for c in spec.components}
    for f in spec.filters:
        for target in f.targets:
            component = by_id[target.component_id]  # el modelo ya comprueba que existe
            assert component.data is not None  # noqa: S101
            dataset = datasets.get(component.data.dataset_id)
            if dataset is not None and dataset.column(target.column) is None:
                issues.append(
                    f"Filtro {f.id}: el dataset {dataset.id} no tiene la columna «{target.column}»"
                )
        if f.source and f.source.dataset_id is not None:
            dataset = datasets.get(f.source.dataset_id)
            if dataset is None:
                issues.append(f"Filtro {f.id}: el dataset {f.source.dataset_id} no está disponible")
            elif f.source.column and dataset.column(f.source.column) is None:
                issues.append(
                    f"Filtro {f.id}: el dataset {dataset.id} no tiene la columna "
                    f"«{f.source.column}»"
                )
        if f.source and f.source.table_id is not None:
            issues.append(f"Filtro {f.id}: las tablas internas no están en el contexto")
    return issues


def _column_issues(spec: DashboardSpec, datasets: dict[int, DatasetInfo]) -> list[str]:
    return [*_component_issues(spec, datasets), *_filter_issues(spec, datasets)][:MAX_ISSUES]


def check_reply(content: str, datasets: list[DatasetInfo]) -> DashboardProposal:
    """Lee la respuesta y valida la especificación propuesta."""
    payload = json_object(content)
    if payload is None:
        return DashboardProposal("", "", "", None, ["La respuesta no es un objeto JSON"])
    text = {
        key: str(payload.get(key) or "").strip()[:limit]
        for key, limit in (("name", 200), ("description", 1000), ("explanation", 4000))
    }
    raw = payload.get("spec")
    if not isinstance(raw, dict):
        return DashboardProposal(**text, spec=None, issues=["Falta el objeto «spec»"])
    try:
        spec = DashboardSpec.model_validate(_normalize(json.loads(json.dumps(raw))))
    except ValidationError as exc:
        return DashboardProposal(**text, spec=None, issues=_validation_issues(exc))
    issues = _column_issues(spec, {d.id: d for d in datasets})
    if not spec.components:
        issues.append("El cuadro no tiene componentes")
    return DashboardProposal(**text, spec=spec, issues=issues)
