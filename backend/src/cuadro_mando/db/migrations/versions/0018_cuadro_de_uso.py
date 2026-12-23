"""cuadro de uso: dataset de auditoría y cuadro de mando predefinido

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-23 07:00:00

Añade ``system_key`` a datasets y cuadros de mando, y crea el dataset del sistema con la
auditoría (lo rellena el planificador) y el cuadro «Uso de la aplicación», ya publicado. Ambos los
ven quienes tienen ``audit.view``. La especificación queda congelada aquí: los cambios posteriores
del cuadro se hacen desde la aplicación o en otra migración.
"""

import datetime as dt
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DATASET_NAME = "Auditoría (uso de la aplicación)"
DASHBOARD_NAME = "Uso de la aplicación"

_dataset = sa.table(
    "dataset",
    sa.column("id", sa.BigInteger()),
    sa.column("kind", sa.String()),
    sa.column("name", sa.String()),
    sa.column("system_key", sa.String()),
    sa.column("row_security", sa.Boolean()),
    sa.column("created_at", cuadro_mando.db.types.UTCDateTime()),
    sa.column("updated_at", cuadro_mando.db.types.UTCDateTime()),
)
_dashboard = sa.table(
    "dashboard",
    sa.column("name", sa.String()),
    sa.column("description", sa.String()),
    sa.column("spec", cuadro_mando.db.types.PortableJSON()),
    sa.column("published_spec", cuadro_mando.db.types.PortableJSON()),
    sa.column("published_at", cuadro_mando.db.types.UTCDateTime()),
    sa.column("revision", sa.Integer()),
    sa.column("system_key", sa.String()),
    sa.column("created_at", cuadro_mando.db.types.UTCDateTime()),
    sa.column("updated_at", cuadro_mando.db.types.UTCDateTime()),
)


def _count(label: str | None = None) -> dict[str, Any]:
    return {"func": "count", "label": label}


def _eq(column: str, value: Any) -> dict[str, Any]:
    return {"column": column, "op": "eq", "value": value}


def usage_spec(dataset_id: int) -> dict[str, Any]:
    """Especificación del cuadro de uso sobre el dataset de auditoría."""

    def data(**kwargs: Any) -> dict[str, Any]:
        return {"dataset_id": dataset_id, **kwargs}

    def at(x: int, y: int, w: int, h: int) -> dict[str, int]:
        return {"x": x, "y": y, "w": w, "h": h}

    errors = {"column": "result", "op": "in", "values": ["failure", "denied"]}
    components = [
        {
            "id": "usuarios",
            "type": "kpi",
            "title": "Usuarios activos",
            "position": at(0, 0, 3, 3),
            "data": data(measures=[{"func": "count_distinct", "column": "username"}]),
        },
        {
            "id": "vistas",
            "type": "kpi",
            "title": "Vistas de cuadros de mando",
            "position": at(3, 0, 3, 3),
            "data": data(measures=[_count()], filters=[_eq("action", "dashboard.view")]),
        },
        {
            "id": "descargas",
            "type": "kpi",
            "title": "Descargas",
            "position": at(6, 0, 3, 3),
            "data": data(measures=[_count()], filters=[_eq("category", "Descarga")]),
        },
        {
            "id": "errores",
            "type": "kpi",
            "title": "Errores y accesos denegados",
            "position": at(9, 0, 3, 3),
            "data": data(measures=[_count()], filters=[errors]),
            "options": {"up_is_good": False},
        },
        {
            "id": "actividad",
            "type": "line",
            "title": "Actividad diaria por tipo de uso",
            "position": at(0, 3, 8, 6),
            "data": data(
                dimensions=["day", "category"],
                measures=[_count("Eventos")],
                sort=[{"column": "day"}],
                limit=5000,
            ),
        },
        {
            "id": "tipos",
            "type": "pie",
            "title": "Tipo de uso",
            "position": at(8, 3, 4, 6),
            "data": data(dimensions=["category"], measures=[_count("Eventos")]),
            "options": {"donut": True},
        },
        {
            "id": "cuadros",
            "type": "bar",
            "title": "Cuadros de mando más vistos",
            "position": at(0, 9, 6, 6),
            "data": data(
                dimensions=["object_name"],
                measures=[_count("Vistas")],
                filters=[_eq("action", "dashboard.view")],
                sort=[{"column": "m0", "desc": True}],
                limit=10,
            ),
            "options": {"horizontal": True},
        },
        {
            "id": "personas",
            "type": "bar",
            "title": "Usuarios con más actividad",
            "position": at(6, 9, 6, 6),
            "data": data(
                dimensions=["username"],
                measures=[_count("Eventos")],
                filters=[{"column": "username", "op": "not_null"}],
                sort=[{"column": "m0", "desc": True}],
                limit=10,
            ),
            "options": {"horizontal": True},
        },
        {
            "id": "ejecuciones",
            "type": "table",
            "title": "Ejecuciones de consultas",
            "position": at(0, 15, 8, 6),
            "data": data(
                dimensions=["object_name"],
                measures=[
                    _count("Ejecuciones"),
                    {
                        "func": "avg",
                        "column": "duration_ms",
                        "label": "Tiempo medio (ms)",
                        "format": "number:0",
                    },
                    {
                        "func": "max",
                        "column": "duration_ms",
                        "label": "Tiempo máximo (ms)",
                        "format": "number:0",
                    },
                    {"func": "sum", "column": "rows", "label": "Filas", "format": "number:0"},
                ],
                filters=[_eq("action", "query.execute")],
                sort=[{"column": "m0", "desc": True}],
                limit=100,
            ),
        },
        {
            "id": "formatos",
            "type": "bar",
            "title": "Descargas por formato",
            "position": at(8, 15, 4, 6),
            "data": data(
                dimensions=["format"],
                measures=[_count("Descargas")],
                filters=[_eq("category", "Descarga"), {"column": "format", "op": "not_null"}],
                sort=[{"column": "m0", "desc": True}],
            ),
        },
        {
            "id": "fallos",
            "type": "table",
            "title": "Errores recientes",
            "position": at(0, 21, 12, 6),
            "data": data(
                columns=[
                    "occurred_at",
                    "username",
                    "action",
                    "object_name",
                    "http_status",
                    "error",
                ],
                filters=[errors],
                sort=[{"column": "occurred_at", "desc": True}],
                limit=200,
            ),
        },
    ]
    with_data = [c["id"] for c in components]
    return {
        "version": 1,
        "row_height": 60,
        "components": components,
        "filters": [
            {
                "id": "periodo",
                "label": "Periodo",
                "type": "date_range",
                "targets": [{"component_id": c, "column": "day"} for c in with_data],
                "default": {"preset": "last_n_days", "n": 30},
            },
            {
                "id": "usuario",
                "label": "Usuario",
                "type": "values",
                "targets": [{"component_id": c, "column": "username"} for c in with_data],
                "source": {"dataset_id": dataset_id, "column": "username"},
            },
            {
                "id": "tipo",
                "label": "Tipo de uso",
                "type": "values",
                "targets": [{"component_id": c, "column": "category"} for c in with_data],
                "source": {"dataset_id": dataset_id, "column": "category"},
            },
        ],
    }


def upgrade() -> None:
    for table in ("dataset", "dashboard"):
        op.add_column(table, sa.Column("system_key", sa.String(length=32), nullable=True))
        op.create_unique_constraint(op.f(f"uq_{table}_system_key"), table, ["system_key"])

    now = dt.datetime.now(dt.UTC)
    bind = op.get_bind()
    bind.execute(
        _dataset.insert().values(
            kind="system",
            name=DATASET_NAME,
            system_key="audit",
            row_security=False,
            created_at=now,
            updated_at=now,
        )
    )
    dataset_id = bind.execute(
        sa.select(_dataset.c.id).where(_dataset.c.system_key == "audit")
    ).scalar_one()
    spec = usage_spec(dataset_id)
    bind.execute(
        _dashboard.insert().values(
            name=DASHBOARD_NAME,
            description="Usuarios activos, cuadros más vistos, descargas, ejecuciones y errores, "
            "a partir de la auditoría. Lo ven quienes pueden consultar la auditoría.",
            spec=spec,
            published_spec=spec,
            published_at=now,
            revision=1,
            system_key="usage",
            created_at=now,
            updated_at=now,
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(_dashboard.delete().where(_dashboard.c.system_key.is_not(None)))
    bind.execute(_dataset.delete().where(_dataset.c.system_key.is_not(None)))
    for table in ("dashboard", "dataset"):
        op.drop_constraint(op.f(f"uq_{table}_system_key"), table, type_="unique")
        op.drop_column(table, "system_key")
