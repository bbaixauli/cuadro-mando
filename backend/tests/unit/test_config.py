import pytest

from cuadro_mando.config import LdapBindMode, LdapSettings, Settings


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


@pytest.mark.parametrize("urls", ["ldaps://a:636, ldap://b", '["ldaps://a:636", "ldap://b"]'])
def test_ldap_listas_separadas_por_comas_o_json(monkeypatch: pytest.MonkeyPatch, urls: str) -> None:
    monkeypatch.setenv("CM_LDAP__ENABLED", "true")
    monkeypatch.setenv("CM_LDAP__URLS", urls)
    monkeypatch.setenv("CM_LDAP__BIND_DN", "cn=svc")
    monkeypatch.setenv("CM_LDAP__BIND_PASSWORD", "secreta")
    monkeypatch.setenv("CM_LDAP__USER_SEARCH_BASE", "dc=x")
    monkeypatch.setenv("CM_LDAP__EXTRA_ATTRIBUTES", "department,employeeType")

    ldap = Settings(_env_file=None).ldap  # type: ignore[call-arg]

    assert ldap.urls == ["ldaps://a:636", "ldap://b"]
    assert ldap.extra_attributes == ["department", "employeeType"]
    assert "secreta" not in repr(ldap)


def test_ldap_desactivado_no_exige_nada() -> None:
    assert LdapSettings().enabled is False


def test_ldap_configuracion_incompleta() -> None:
    with pytest.raises(ValueError, match="URLS"):
        LdapSettings(enabled=True, user_search_base="dc=x")
    with pytest.raises(ValueError, match="USER_DN_TEMPLATE"):
        LdapSettings(
            enabled=True,
            urls=["ldap://x"],
            bind_mode=LdapBindMode.DIRECT,
            user_search_base="dc=x",
        )
    with pytest.raises(ValueError, match="BIND_DN"):
        LdapSettings(enabled=True, urls=["ldap://x"], user_search_base="dc=x")
    with pytest.raises(ValueError, match="USER_SEARCH_BASE"):
        LdapSettings.model_validate(
            {"enabled": True, "urls": ["ldap://x"], "bind_dn": "cn=a", "bind_password": "b"}
        )
