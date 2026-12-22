from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_live(client: TestClient) -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {}}


def test_ready_ok(app: FastAPI, client: TestClient) -> None:
    app.state.health_checks = {"database": lambda: None, "redis": lambda: None}

    response = client.get("/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert set(body["checks"]) == {"database", "redis"}


def test_ready_con_dependencia_caida(app: FastAPI, client: TestClient) -> None:
    def caida() -> None:
        raise ConnectionError("sin conexión a 10.0.0.1")

    app.state.health_checks = {"database": lambda: None, "redis": caida}

    response = client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error"
    assert body["checks"]["database"]["status"] == "ok"
    # Solo el tipo de error: no se exponen direcciones ni mensajes internos.
    assert body["checks"]["redis"]["error"] == "ConnectionError"
    assert "10.0.0.1" not in response.text
