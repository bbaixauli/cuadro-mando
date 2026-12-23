"""Cuadro de uso de la aplicación: dataset de auditoría del sistema y cuadro predefinido."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from cuadro_mando.dashboards.spec import DashboardSpec
from tests.integration.api.conftest import USER_PASSWORD, login

AddUser = Callable[..., int]
AddRole = Callable[..., int]
NewClient = Callable[[], TestClient]


def _cuadro_de_uso(c: TestClient) -> dict[str, Any] | None:
    cuadros = c.get("/api/v1/dashboards").json()
    return next((d for d in cuadros if d["system"]), None)


def test_cuadro_de_uso_para_quien_ve_la_auditoria(
    client: TestClient, add_user: AddUser, add_role: AddRole, new_client: NewClient
) -> None:
    add_role("Auditores", ["audit.view"], users=[add_user("auditora")])
    add_user("curioso")
    login(client, "auditora", USER_PASSWORD)

    # Instalado por la migración, publicado y con una especificación válida.
    uso = client.get("/api/v1/audit/usage").json()
    assert uso["dashboard_id"] is not None
    resumen = _cuadro_de_uso(client)
    assert resumen is not None
    assert resumen["id"] == uso["dashboard_id"]
    assert resumen["name"] == "Uso de la aplicación"
    assert resumen["permissions"] == ["view", "download"]
    detalle = client.get(f"/api/v1/dashboards/{uso['dashboard_id']}").json()
    assert detalle["draft"] is False
    spec = DashboardSpec.model_validate(detalle["spec"])
    assert len(spec.components) == 11
    assert {f.id for f in spec.filters} == {"periodo", "usuario", "tipo"}

    # Sin generar, el dataset no tiene datos.
    sin_datos = client.post(
        f"/api/v1/dashboards/{uso['dashboard_id']}/components/usuarios/data", json={}
    )
    assert sin_datos.status_code == 409

    # Se generan: el inicio de sesión y la vista del cuadro ya están.
    generado = client.post("/api/v1/audit/usage/refresh")
    assert generado.status_code == 200, generado.text
    assert generado.json()["events"] >= 2
    assert generado.json()["refreshed_at"] is not None

    def datos(componente: str, **valores: Any) -> list[list[Any]]:
        respuesta = client.post(
            f"/api/v1/dashboards/{uso['dashboard_id']}/components/{componente}/data",
            json={"values": valores},
        )
        assert respuesta.status_code == 200, (componente, respuesta.text)
        filas: list[list[Any]] = respuesta.json()["rows"]
        return filas

    # Todos los componentes funcionan con el dataset generado.
    for componente in spec.components:
        datos(componente.id)
    assert datos("usuarios") == [[1]]
    assert datos("vistas") == [[1]]
    assert datos("cuadros") == [["Uso de la aplicación", 1]]
    assert ["Acceso", 1] in datos("tipos")
    assert datos("usuarios", usuario=["nadie"]) == [[0]]

    # Las opciones de los filtros salen del dataset.
    opciones = client.get(f"/api/v1/dashboards/{uso['dashboard_id']}/filters/tipo/values")
    assert {o["value"] for o in opciones.json()["options"]} >= {"Acceso", "Visualización"}

    # El dataset aparece con etiquetas y se puede descargar.
    dataset = client.get(f"/api/v1/datasets/{uso['dataset_id']}").json()
    assert dataset["kind"] == "system"
    assert "download" in dataset["permissions"]
    etiquetas = {c["name"]: c["label"] for c in dataset["columns"]}
    assert etiquetas["category"] == "Tipo de uso"

    # No se puede borrar, ni siquiera quien puede editarlo.
    admin = new_client()
    add_user("admin2", is_superuser=True)
    login(admin, "admin2", USER_PASSWORD)
    borrar = admin.delete(f"/api/v1/dashboards/{uso['dashboard_id']}")
    assert borrar.status_code == 409
    assert borrar.json()["error"]["code"] == "system_object"

    # Sin permiso de auditoría no se ve.
    curioso = new_client()
    login(curioso, "curioso", USER_PASSWORD)
    assert _cuadro_de_uso(curioso) is None
    assert curioso.get(f"/api/v1/dashboards/{uso['dashboard_id']}").status_code == 404
    assert curioso.get(f"/api/v1/datasets/{uso['dataset_id']}").status_code == 404
    assert curioso.post("/api/v1/audit/usage/refresh").status_code == 403
