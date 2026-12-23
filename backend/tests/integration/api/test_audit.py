from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.audit import AuditAction, AuditContext, purge, record
from cuadro_mando.db.models import AuditEvent
from cuadro_mando.db.models.audit import AuditEventImmutableError
from tests.integration.api.conftest import USER_PASSWORD, login

AddUser = Callable[..., int]
AddRole = Callable[..., int]


def _events(engine: Engine) -> list[AuditEvent]:
    with Session(engine) as db:
        return list(db.scalars(select(AuditEvent).order_by(AuditEvent.id)))


def _search(client: TestClient, **params: Any) -> dict[str, Any]:
    respuesta = client.get("/api/v1/audit/events", params=params)
    assert respuesta.status_code == 200, respuesta.text
    body: dict[str, Any] = respuesta.json()
    return body


@pytest.fixture
def auditora(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    """``client`` con sesión de una usuaria que puede consultar la auditoría."""
    usuaria = add_user("auditora")
    add_role("Auditores", ["audit.view"], users=[usuaria])
    login(client, "auditora", USER_PASSWORD)
    return client


def test_login_correcto_y_fallido_quedan_registrados(
    client: TestClient, add_user: AddUser, migrated_engine: Engine
) -> None:
    ana = add_user("ana")

    client.post(
        "/api/v1/auth/login",
        json={"username": "Ana", "password": "mala-clave-123"},
        headers={"User-Agent": "Navegador/1.0"},
    )
    client.post("/api/v1/auth/login", json={"username": "nadie", "password": "mala-clave-123"})
    login(client, "ana", USER_PASSWORD)

    fallo, desconocido, correcto = _events(migrated_engine)
    assert (fallo.action, fallo.result, fallo.user_id, fallo.username) == (
        "auth.login",
        "failure",
        ana,
        "ana",
    )
    assert fallo.detail == {"reason": "invalid_credentials"}
    assert fallo.user_agent == "Navegador/1.0"
    assert fallo.client_ip == "testclient"
    assert fallo.request_id
    assert fallo.duration_ms is not None
    assert (desconocido.user_id, desconocido.username) == (None, "nadie")
    assert (correcto.action, correcto.result, correcto.user_id) == ("auth.login", "success", ana)
    assert correcto.detail == {"source": "local"}


def test_cuenta_bloqueada_registra_el_motivo(
    client: TestClient, add_user: AddUser, migrated_engine: Engine
) -> None:
    add_user("ana")
    for _ in range(4):  # el máximo en los tests es 3
        client.post("/api/v1/auth/login", json={"username": "ana", "password": "mala-clave-123"})

    motivos = [e.detail["reason"] for e in _events(migrated_engine) if e.detail]
    assert motivos[-1] == "account_locked"


def test_logout_y_cambio_de_contrasena(
    client: TestClient, add_user: AddUser, migrated_engine: Engine
) -> None:
    ana = add_user("ana")
    login(client, "ana", USER_PASSWORD)

    client.post(
        "/api/v1/auth/password",
        json={"current_password": USER_PASSWORD, "new_password": "Otra-Clave-Larga-2026"},
    )
    client.post("/api/v1/auth/logout")

    acciones = [(e.action, e.user_id) for e in _events(migrated_engine)]
    assert acciones == [
        ("auth.login", ana),
        ("auth.password_change", ana),
        ("auth.logout", ana),
    ]


def test_cambios_de_usuarios_registran_actor_objeto_y_detalle(
    client: TestClient, add_user: AddUser, add_role: AddRole, migrated_engine: Engine
) -> None:
    jefa = add_user("jefa", is_superuser=True)
    lectores = add_role("Lectores")
    login(client, "jefa", USER_PASSWORD)

    creado = client.post(
        "/api/v1/users",
        json={
            "username": "luis",
            "display_name": "Luis",
            "password": "Clave-Robusta-2026",
            "role_ids": [lectores],
        },
    ).json()
    client.patch(f"/api/v1/users/{creado['id']}", json={"is_active": False, "role_ids": []})
    client.post(
        f"/api/v1/users/{creado['id']}/password", json={"password": "Otra-Clave-Robusta-2026"}
    )
    client.post(f"/api/v1/users/{creado['id']}/unlock")

    eventos = _events(migrated_engine)[1:]  # sin el login
    assert [e.action for e in eventos] == [
        "user.create",
        "user.update",
        "user.password_reset",
        "user.unlock",
    ]
    assert {(e.user_id, e.object_type, e.object_id, e.object_name) for e in eventos} == {
        (jefa, "user", str(creado["id"]), "luis")
    }
    assert eventos[0].detail == {"is_superuser": False, "roles": ["Lectores"]}
    assert eventos[1].detail == {"changes": {"is_active": False, "roles": []}}
    # Nunca se guardan contraseñas.
    assert eventos[2].detail == {"must_change_password": True}


def test_cambios_de_roles(client: TestClient, add_user: AddUser, migrated_engine: Engine) -> None:
    add_user("jefa", is_superuser=True)
    login(client, "jefa", USER_PASSWORD)

    rol = client.post(
        "/api/v1/roles", json={"name": "Ventas", "permissions": ["queries.create"]}
    ).json()
    client.patch(f"/api/v1/roles/{rol['id']}", json={"description": "Equipo comercial"})
    client.put(f"/api/v1/roles/{rol['id']}/grants/dashboard/7", json={"permissions": ["view"]})
    client.delete(f"/api/v1/roles/{rol['id']}")

    eventos = _events(migrated_engine)[1:]
    assert [(e.action, e.object_name) for e in eventos] == [
        ("role.create", "Ventas"),
        ("role.update", "Ventas"),
        ("role.object_grant", "Ventas"),
        ("role.delete", "Ventas"),
    ]
    assert eventos[0].detail == {"permissions": ["queries.create"], "ldap_groups": []}
    assert eventos[1].detail == {"changes": {"description": "Equipo comercial"}}
    assert eventos[2].detail == {"object": "dashboard:7", "permissions": ["view"]}


def test_tokens_registran_prefijo_pero_no_el_valor(
    client: TestClient, add_user: AddUser, migrated_engine: Engine
) -> None:
    ana = add_user("ana")
    login(client, "ana", USER_PASSWORD)

    creado = client.post("/api/v1/tokens", json={"name": "Informes", "scopes": ["read"]}).json()
    client.delete(f"/api/v1/tokens/{creado['id']}")

    alta, baja = _events(migrated_engine)[1:]
    assert (alta.action, baja.action) == ("token.create", "token.revoke")
    assert (alta.user_id, alta.object_type, alta.object_name) == (ana, "token", "Informes")
    assert alta.detail is not None
    assert alta.detail["prefix"] == creado["prefix"]
    assert alta.detail["owner"] == "ana"
    assert alta.detail["scopes"] == ["read"]
    assert creado["token"] not in str(alta.detail)


def test_operacion_fallida_no_deja_evento(
    client: TestClient, add_user: AddUser, add_role: AddRole, migrated_engine: Engine
) -> None:
    add_user("jefa", is_superuser=True)
    add_role("Ventas")
    login(client, "jefa", USER_PASSWORD)

    respuesta = client.post("/api/v1/roles", json={"name": "Ventas"})

    assert respuesta.status_code == 409
    assert [e.action for e in _events(migrated_engine)] == ["auth.login"]


def test_consultar_la_auditoria_exige_permiso(client: TestClient, add_user: AddUser) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)

    assert client.get("/api/v1/audit/events").status_code == 403
    assert client.get("/api/v1/audit/catalog").status_code == 403


def test_catalogo(auditora: TestClient) -> None:
    catalogo = auditora.get("/api/v1/audit/catalog").json()

    assert "auth.login" in catalogo["actions"]
    assert catalogo["results"] == ["success", "failure", "denied"]


def test_busqueda_filtra_ordena_y_pagina(
    auditora: TestClient, add_user: AddUser, new_client: Callable[[], TestClient]
) -> None:
    add_user("ana")
    otro = new_client()
    otro.post("/api/v1/auth/login", json={"username": "ana", "password": "mala-clave-123"})
    login(otro, "ana", USER_PASSWORD)
    otro.post("/api/v1/tokens", json={"name": "Informes", "scopes": ["read"]})

    todos = _search(auditora)
    assert todos["total"] == 4  # login de auditora + 3 de ana
    fechas = [e["occurred_at"] for e in todos["items"]]
    assert fechas == sorted(fechas, reverse=True)
    assert todos["items"][0]["action"] == "token.create"

    assert _search(auditora, username="AN")["total"] == 3
    assert _search(auditora, result="failure")["items"][0]["username"] == "ana"
    acciones = _search(auditora, action=["auth.login", "token.create"], username="ana")
    assert acciones["total"] == 3
    assert _search(auditora, object_type="token")["total"] == 1

    pagina = _search(auditora, limit=2, offset=2)
    assert [e["id"] for e in pagina["items"]] == [e["id"] for e in todos["items"][2:4]]

    futuro = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)).isoformat()
    assert _search(auditora, since=futuro)["total"] == 0
    assert _search(auditora, until=futuro)["total"] == 4


def test_busqueda_rechaza_fechas_sin_zona(auditora: TestClient) -> None:
    respuesta = auditora.get("/api/v1/audit/events", params={"since": "2026-01-01T00:00:00"})

    assert respuesta.status_code == 422


def test_los_eventos_no_se_modifican_ni_borran_con_el_orm(
    client: TestClient, add_user: AddUser, migrated_engine: Engine
) -> None:
    add_user("ana")
    login(client, "ana", USER_PASSWORD)

    with Session(migrated_engine) as db:
        evento = db.scalars(select(AuditEvent)).one()
        evento.result = "failure"
        with pytest.raises(AuditEventImmutableError):
            db.flush()
        db.rollback()
        db.delete(db.scalars(select(AuditEvent)).one())
        with pytest.raises(AuditEventImmutableError):
            db.flush()


def test_llamadas_con_token_quedan_registradas(
    auditora: TestClient, app: FastAPI, migrated_engine: Engine
) -> None:
    creado = auditora.post("/api/v1/tokens", json={"name": "Integración", "scopes": ["read"]})
    assert creado.status_code == 201, creado.text
    token = creado.json()
    with TestClient(app) as api:
        cabecera = {"Authorization": f"Bearer {token['token']}"}
        assert api.get("/api/v1/datasets/999999/data", headers=cabecera).status_code == 404
        # Sin token (sesión web), no se registra la llamada.
        auditora.get("/api/v1/audit/catalog")
        llamadas = [e for e in _events(migrated_engine) if e.action == "api.call"]
    assert len(llamadas) == 1
    llamada = llamadas[0]
    assert (llamada.username, llamada.result, llamada.object_type, llamada.object_name) == (
        "auditora",
        "failure",
        "token",
        "Integración",
    )
    assert llamada.user_id is not None
    assert llamada.detail == {
        "method": "GET",
        "path": "/api/v1/datasets/999999/data",
        "status": 404,
        "token": token["prefix"],
    }
    assert llamada.duration_ms is not None


def test_exportar_la_auditoria(auditora: TestClient, migrated_engine: Engine) -> None:
    respuesta = auditora.get(
        "/api/v1/audit/events/export",
        params={"action": "auth.login", "format": "csv", "csv_delimiter": ";"},
    )
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.headers["x-row-count"] == "1"
    assert respuesta.headers["x-truncated"] == "false"
    assert respuesta.headers["content-disposition"].startswith('attachment; filename="auditoria-')
    lineas = respuesta.content.decode("utf-8-sig").splitlines()
    assert lineas[0].startswith("Fecha;Usuario;Acción;Resultado;")
    assert len(lineas) == 2
    assert ";auditora;auth.login;success;" in lineas[1]

    excel = auditora.get("/api/v1/audit/events/export", params={"format": "xlsx"})
    assert excel.status_code == 200
    assert excel.content[:2] == b"PK"
    json_ = auditora.get("/api/v1/audit/events/export", params={"format": "json"}).json()
    assert {e["action"] for e in json_} >= {"auth.login", "audit.export"}

    exportaciones = [e for e in _events(migrated_engine) if e.action == "audit.export"]
    assert exportaciones[0].detail == {
        "format": "csv",
        "rows": 1,
        "filters": {"action": ["auth.login"]},
    }


def test_exportar_exige_permiso(client: TestClient, add_user: AddUser) -> None:
    add_user("curiosa")
    login(client, "curiosa", USER_PASSWORD)
    assert client.get("/api/v1/audit/events/export").status_code == 403


def test_purga_por_antiguedad(migrated_engine: Engine, clean_users: None) -> None:
    ahora = dt.datetime(2026, 12, 23, tzinfo=dt.UTC)
    with Session(migrated_engine) as db:
        for dias in (400, 100, 1):
            evento = record(db, AuditAction.LOGIN, AuditContext(), username=f"hace-{dias}")
            evento.occurred_at = ahora - dt.timedelta(days=dias)
        db.commit()
        assert purge(db, 0, ahora) == 0
        assert purge(db, 365, ahora) == 1
        db.commit()
    eventos = _events(migrated_engine)
    assert [e.username for e in eventos if e.action == "auth.login"] == ["hace-100", "hace-1"]
    purga = [e for e in eventos if e.action == "audit.purge"]
    assert len(purga) == 1
    assert purga[0].detail == {
        "deleted": 1,
        "before": "2025-12-23T00:00:00+00:00",
        "retention_days": 365,
    }
