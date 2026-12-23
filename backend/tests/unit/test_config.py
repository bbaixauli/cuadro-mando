import pytest

from cuadro_mando.config import LdapBindMode, LdapSettings, LlmDataPolicy, LlmSettings, Settings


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


def test_politica_de_datos_del_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    estricta = LlmSettings().limits()
    assert estricta.policy == LlmDataPolicy.STRICT
    assert not estricta.datasets_allowed_by_default
    assert (estricta.sample_rows, estricta.component_rows, estricta.example_values) == (20, 50, 0)

    local = LlmSettings(data_policy=LlmDataPolicy.LOCAL).limits()
    assert local.datasets_allowed_by_default
    assert (local.sample_rows, local.component_rows, local.example_values) == (100, 200, 5)

    # Los ajustes cambian los valores de la política, pero en modo estricto nunca hay ejemplos.
    monkeypatch.setenv("CM_LLM__SAMPLE_ROWS", "0")
    monkeypatch.setenv("CM_LLM__EXAMPLE_VALUES", "3")
    limites = Settings(_env_file=None).llm.limits()  # type: ignore[call-arg]
    assert (limites.sample_rows, limites.example_values) == (0, 0)
    monkeypatch.setenv("CM_LLM__DATA_POLICY", "local")
    limites = Settings(_env_file=None).llm.limits()  # type: ignore[call-arg]
    assert (limites.sample_rows, limites.example_values) == (0, 3)
