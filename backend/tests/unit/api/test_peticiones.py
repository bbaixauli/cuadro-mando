import json
import logging

import pytest
from fastapi.testclient import TestClient

from cuadro_mando.main import create_app
from tests.unit.api.conftest import make_settings


def test_genera_request_id(client: TestClient) -> None:
    response = client.get("/health/live")

    assert len(response.headers["X-Request-ID"]) == 32


def test_propaga_request_id_valido(client: TestClient) -> None:
    response = client.get("/health/live", headers={"X-Request-ID": "abc-123.x"})

    assert response.headers["X-Request-ID"] == "abc-123.x"


def test_sustituye_request_id_no_valido(client: TestClient) -> None:
    response = client.get("/health/live", headers={"X-Request-ID": "malo\r\ninyectado"})

    assert response.headers["X-Request-ID"] != "malo\r\ninyectado"


def test_log_json_con_request_id(capsys: pytest.CaptureFixture[str]) -> None:
    app = create_app(make_settings(log_format="json"))
    with TestClient(app) as client:
        client.get("/health/live", headers={"X-Request-ID": "traza-1"})

    lines = [
        json.loads(line) for line in capsys.readouterr().err.splitlines() if line.startswith("{")
    ]
    peticion = next(line for line in lines if line.get("event") == "peticion")
    assert peticion["request_id"] == "traza-1"
    assert peticion["path"] == "/health/live"
    assert peticion["status"] == 200
    assert "timestamp" in peticion


def test_info(client: TestClient) -> None:
    response = client.get("/api/v1/info")

    assert response.status_code == 200
    assert response.json()["environment"] == "test"


def test_openapi_disponible(client: TestClient) -> None:
    schema = client.get("/api/v1/openapi.json").json()

    assert "/api/v1/info" in schema["paths"]
    assert client.get("/api/v1/docs").status_code == 200


def test_sin_documentacion_interactiva_en_produccion() -> None:
    app = create_app(make_settings(environment="production"))
    with TestClient(app) as client:
        assert client.get("/api/v1/docs").status_code == 404
        assert client.get("/api/v1/openapi.json").status_code == 200


def test_log_sin_color_message(capsys: pytest.CaptureFixture[str]) -> None:
    create_app(make_settings(log_format="json"))
    logging.getLogger("uvicorn.error").info("hola %s", "x", extra={"color_message": "\x1b[1mhola"})

    linea = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert linea["event"] == "hola x"
    assert "color_message" not in linea
