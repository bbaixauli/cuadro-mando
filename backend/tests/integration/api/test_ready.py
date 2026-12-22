from fastapi.testclient import TestClient

from cuadro_mando.main import create_app
from tests.support.containers import DbParams
from tests.unit.api.conftest import make_settings


def test_ready_con_servicios_reales(internal_db: DbParams, redis_url: str) -> None:
    settings = make_settings(database={"url": internal_db.sqlalchemy_url}, redis={"url": redis_url})
    with TestClient(create_app(settings)) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200, response.text
    checks = response.json()["checks"]
    assert checks["database"]["status"] == "ok"
    assert checks["redis"]["status"] == "ok"


def test_ready_con_redis_caido(internal_db: DbParams) -> None:
    settings = make_settings(
        database={"url": internal_db.sqlalchemy_url}, redis={"url": "redis://127.0.0.1:1/0"}
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["checks"]["redis"]["status"] == "error"
