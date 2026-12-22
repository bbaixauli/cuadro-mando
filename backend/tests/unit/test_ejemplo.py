from faker import Faker

import cuadro_mando
from tests.support.containers import DbParams


def test_version_definida() -> None:
    assert cuadro_mando.__version__


def test_dbparams_url_roundtrip(faker: Faker) -> None:
    password = faker.password(special_chars=True)
    params = DbParams("postgres", "db.local", 5433, "usuario", password, "datos")

    assert DbParams.from_url("postgres", params.sqlalchemy_url) == params


def test_dbparams_oracle_service_name() -> None:
    params = DbParams.from_url("oracle", "oracle+oracledb://u:p@h:1522/?service_name=ORCLPDB1")

    assert params.database == "ORCLPDB1"
    assert params.port == 1522
