from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.db.models import AppConfig
from tests.factories import crear_app_config


def test_crear_y_leer(session: Session, factories: None) -> None:
    creado = crear_app_config(value={"modelo": "gpt", "temperatura": 0.2})
    session.expunge_all()

    leido = session.scalars(select(AppConfig).where(AppConfig.name == creado.name)).one()

    assert leido.value == {"modelo": "gpt", "temperatura": 0.2}
    assert leido.created_at.tzinfo is not None


def test_actualizar_cambia_updated_at(session: Session, factories: None) -> None:
    config = crear_app_config()
    antes = config.updated_at

    config.value = {"activo": False}
    session.flush()

    assert config.updated_at > antes
