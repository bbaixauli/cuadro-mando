import pytest

from cuadro_mando.config import Settings


def test_config_desde_variables_de_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CM_DATABASE__URL", "oracle+oracledb://u:p@h:1521/?service_name=S")
    monkeypatch.setenv("CM_DATABASE__POOL_SIZE", "3")
    monkeypatch.setenv("CM_DATABASE__ORACLE_COMPAT_VERSION", "[19, 3]")

    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.database.url.get_secret_value().startswith("oracle+oracledb://")
    assert settings.database.pool_size == 3
    assert settings.database.oracle_compat_version == (19, 3)


def test_la_url_no_se_muestra_en_repr() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert "cuadro_mando@" not in repr(settings)
