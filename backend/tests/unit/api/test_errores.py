from fastapi.testclient import TestClient


def test_error_de_negocio(client: TestClient) -> None:
    response = client.get("/_test/no-encontrado")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["message"] == "La consulta no existe"
    assert error["detail"] == {"id": 7}
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_error_de_validacion(client: TestClient) -> None:
    response = client.post("/_test/validacion", json={"cantidad": "muchas"})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["detail"][0]["loc"] == ["body", "cantidad"]


def test_ruta_inexistente(client: TestClient) -> None:
    response = client.get("/no-existe")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_error_no_controlado_no_expone_detalles(client: TestClient) -> None:
    response = client.get("/_test/fallo")

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert "secreto" not in response.text
    assert error["request_id"] == response.headers["X-Request-ID"]
