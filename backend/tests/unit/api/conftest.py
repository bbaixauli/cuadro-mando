from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from cuadro_mando.api.errors import NotFoundError
from cuadro_mando.config import Settings
from cuadro_mando.main import create_app


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {"environment": "test", "log_format": "json"} | overrides
    return Settings(_env_file=None, **values)  # type: ignore[call-arg, arg-type]


class Item(BaseModel):
    cantidad: int


def add_test_routes(app: FastAPI) -> None:
    @app.get("/_test/no-encontrado")
    def no_encontrado() -> None:
        raise NotFoundError("La consulta no existe", detail={"id": 7})

    @app.post("/_test/validacion")
    def validacion(item: Item) -> Item:
        return item

    @app.get("/_test/fallo")
    def fallo() -> None:
        raise RuntimeError("secreto interno")


@pytest.fixture
def app() -> FastAPI:
    application = create_app(make_settings())
    add_test_routes(application)
    return application


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    # Sin servicios externos: los healthchecks reales se sustituyen en cada prueba que los use.
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
