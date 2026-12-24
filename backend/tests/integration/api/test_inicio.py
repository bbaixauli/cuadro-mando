"""Página de inicio (#121): usados recientemente, sugerencias, planificadas y estado compacto."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from cuadro_mando.datasets.snapshots import dataset_for_query
from cuadro_mando.db.models import (
    AuditEvent,
    DatasetSnapshot,
    DeliveryRun,
    QueryDelivery,
    SavedQuery,
)
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_dashboards import create_ventas
from tests.integration.api.test_envios import _otra
from tests.integration.api.test_jobs import _query
from tests.support.containers import DbParams

AddUser = Callable[..., int]
AddRole = Callable[..., int]
NewClient = Callable[[], TestClient]

AHORA = dt.datetime.now(dt.UTC)


def _home(c: TestClient) -> dict[str, Any]:
    respuesta = c.get("/api/v1/me/home")
    assert respuesta.status_code == 200, respuesta.text
    datos: dict[str, Any] = respuesta.json()
    return datos


def _evento(  # noqa: PLR0917 (campos del evento)
    db: Session,
    user_id: int,
    action: str,
    object_type: str,
    object_id: int,
    dias: float,
    result: str = "success",
) -> None:
    db.add(
        AuditEvent(
            occurred_at=AHORA - dt.timedelta(days=dias),
            user_id=user_id,
            username="x",
            action=action,
            result=result,
            object_type=object_type,
            object_id=str(object_id),
        )
    )


def test_usados_recientemente_y_sugerencias(
    client: TestClient,
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
    migrated_engine: Engine,
) -> None:
    ventas = create_ventas(client, add_user, add_role)
    autora = client.get("/api/v1/auth/me").json()["user"]["id"]
    cuadro = client.post("/api/v1/dashboards", json={"name": "Comercial", "spec": {}}).json()
    otro = client.post("/api/v1/dashboards", json={"name": "Padrón", "spec": {}}).json()
    assert client.post(f"/api/v1/dashboards/{cuadro['id']}/publish").status_code == 200

    # Sin actividad: los cuadros publicados más recientes, como sugerencia.
    inicio = _home(client)
    assert inicio["recent"] == []
    assert [s["name"] for s in inicio["suggested"]] == ["Comercial"]
    assert inicio["scheduled"] is None
    assert inicio["status"] is None

    with Session(migrated_engine) as db, db.begin():
        _evento(db, autora, "dashboard.view", "dashboard", cuadro["id"], 2)
        _evento(db, autora, "dashboard.view", "dashboard", cuadro["id"], 5)
        # La descarga del dataset de la tabla cuenta como uso de la tabla.
        _evento(db, autora, "dataset.download", "dataset", ventas["dataset_id"], 1)
        # No cuentan: más de 90 días, fallidas, otras acciones u otros usuarios.
        _evento(db, autora, "dashboard.view", "dashboard", otro["id"], 100)
        _evento(db, autora, "dashboard.view", "dashboard", otro["id"], 1, result="denied")
        _evento(db, autora, "dashboard.update", "dashboard", otro["id"], 1)
        _evento(db, autora + 1000, "dashboard.view", "dashboard", otro["id"], 1)
        # Un objeto borrado no aparece.
        _evento(db, autora, "dashboard.view", "dashboard", 999999, 1)

    inicio = _home(client)
    assert [(r["object_type"], r["name"]) for r in inicio["recent"]] == [
        ("table", "Ventas"),
        ("dashboard", "Comercial"),
    ]
    usado = dt.datetime.fromisoformat(inicio["recent"][1]["used_at"])
    assert abs(usado - (AHORA - dt.timedelta(days=2))) < dt.timedelta(seconds=5)
    assert inicio["suggested"] == []

    # Otro usuario que no ve la tabla: solo el cuadro que se comparte con él.
    lectores = add_role("Lectores", users=[(lector_id := add_user("lector"))])
    compartir = f"/api/v1/sharing/dashboard/{cuadro['id']}/roles/{lectores}"
    assert client.put(compartir, json={"permissions": ["view"]}).status_code == 200
    with Session(migrated_engine) as db, db.begin():
        _evento(db, lector_id, "dataset.download", "dataset", ventas["dataset_id"], 1)
        _evento(db, lector_id, "dashboard.view", "dashboard", cuadro["id"], 3)
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)
    assert [r["name"] for r in _home(lector)["recent"]] == ["Comercial"]


def _ejecuciones(engine: Engine, bien: dict[str, Any], mal: dict[str, Any]) -> None:
    with Session(engine) as db, db.begin():
        datasets = {
            c["id"]: dataset_for_query(db, db.get_one(SavedQuery, c["id"])).id for c in (bien, mal)
        }

        def snapshot(
            qid: int, status: str, dias: float, trigger: str = "schedule", **extra: Any
        ) -> DatasetSnapshot:
            s = DatasetSnapshot(
                dataset_id=datasets[qid],
                status=status,
                started_at=AHORA - dt.timedelta(days=dias),
                finished_at=AHORA - dt.timedelta(days=dias),
                trigger_type=trigger,
                **extra,
            )
            db.add(s)
            db.flush()
            return s

        # Falló hace 3 días y luego fue bien, pero su entrega falló.
        snapshot(bien["id"], "failed", 3, error="Caída")
        ultima = snapshot(bien["id"], "success", 1, row_count=1234)
        envio = QueryDelivery(
            query_id=bien["id"], name="Correo", kind="email", export_format="csv", options={}
        )
        db.add(envio)
        db.flush()
        for resultado in ("success", "failed", "queued"):
            db.add(
                DeliveryRun(
                    delivery_id=envio.id, snapshot_id=ultima.id, status=resultado, created_at=AHORA
                )
            )
        snapshot(mal["id"], "failed", 0.5, error="Tabla inexistente")
        # Una ejecución manual no cuenta.
        snapshot(mal["id"], "success", 0.1, trigger="manual")


def test_planificadas_que_puede_editar_y_estado(  # noqa: PLR0917 (fixtures)
    client: TestClient,
    add_user: AddUser,
    add_role: AddRole,
    new_client: NewClient,
    migrated_engine: Engine,
    fuente: DbParams,
) -> None:
    autor = add_user("autor")
    add_role("Autores", ["queries.create", "connections.manage"], users=[autor])
    login(client, "autor", USER_PASSWORD)
    sql = "SELECT 1 AS n WHERE 1 <= :hasta"
    bien = _query(client, fuente, sql=sql)
    mal, pausada = (_otra(client, bien["connection"]["id"], sql) for _ in range(2))
    for consulta in (bien, mal, pausada):
        plan = {"cron": "0 6 * * *", "values": {"hasta": 1}, "max_retries": 0}
        if consulta is pausada:
            plan["enabled"] = False
        respuesta = client.put(f"/api/v1/queries/{consulta['id']}/schedule", json=plan)
        assert respuesta.status_code == 200, respuesta.text

    _ejecuciones(migrated_engine, bien, mal)

    inicio = _home(client)
    planificadas = inicio["scheduled"]
    assert planificadas["total"] == 3
    assert planificadas["failed_recently"] == 2
    nombres = [q["name"] for q in planificadas["items"]]
    # Las que fallan primero (ejecución o entrega) y la pausada al final.
    assert set(nombres[:2]) == {bien["name"], mal["name"]}
    assert nombres[2] == pausada["name"]
    por_id = {q["query_id"]: q for q in planificadas["items"]}
    assert por_id[bien["id"]]["last_run"]["row_count"] == 1234
    assert por_id[bien["id"]]["deliveries"] == {
        "success": 1,
        "failed": 1,
        "pending": 1,
        "skipped": 0,
    }
    assert por_id[mal["id"]]["last_run"]["error"] == "Tabla inexistente"
    assert por_id[mal["id"]]["deliveries"] is None
    assert por_id[pausada["id"]]["last_run"] is None
    assert por_id[pausada["id"]]["next_run_at"] is None
    assert por_id[bien["id"]]["next_run_at"] is not None
    assert inicio["status"] is None

    # Quien solo puede verlas no las tiene en su inicio.
    lectores = add_role("Lectores", users=[add_user("lector")])
    compartir = f"/api/v1/sharing/query/{bien['id']}/roles/{lectores}"
    assert client.put(compartir, json={"permissions": ["view"]}).status_code == 200
    lector = new_client()
    login(lector, "lector", USER_PASSWORD)
    assert _home(lector)["scheduled"] is None

    # Con «system.status», el estado compacto: sin worker ni planificador en la prueba.
    add_role("Supervisión", ["system.status"], users=[add_user("supervisora")])
    supervisora = new_client()
    login(supervisora, "supervisora", USER_PASSWORD)
    estado = {c["key"]: c["status"] for c in _home(supervisora)["status"]}
    assert estado == {
        "database": "ok",
        "redis": "ok",
        "workers": "error",
        "scheduler": "error",  # hay consultas planificadas activas
    }
