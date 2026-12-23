"""Cliente LDAP contra OpenLDAP con TLS y CA autofirmada (contenedor de pruebas)."""

from __future__ import annotations

import socket
from typing import Any

import pytest

from cuadro_mando.auth import ldap as ldap_module
from cuadro_mando.auth.ldap import LdapAuthenticator, LdapUnavailableError
from cuadro_mando.config import LdapSettings
from tests.support.containers import LdapParams

pytestmark = pytest.mark.integration


def _settings(ldap: LdapParams, **overrides: object) -> LdapSettings:
    assert ldap.tls_port is not None
    values: dict[str, object] = {
        "enabled": True,
        "urls": [f"ldaps://{ldap.host}:{ldap.tls_port}"],
        "ca_file": ldap.ca_file,
        "bind_mode": "search",
        "bind_dn": ldap.bind_dn,
        "bind_password": ldap.bind_password,
        "user_search_base": f"ou=usuarios,{ldap.base_dn}",
        "user_search_filter": "(uid={username})",
        "extra_attributes": ["departmentNumber"],
        "group_search_base": f"ou=grupos,{ldap.base_dn}",
        "timeout_seconds": 5,
    } | overrides
    return LdapSettings.model_validate(values)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_busqueda_y_bind_por_ldaps(ldap_server: LdapParams) -> None:
    user = LdapAuthenticator(_settings(ldap_server)).authenticate(" Ana ", "ana-pass")

    assert user is not None
    assert user.dn == "uid=ana,ou=usuarios,dc=example,dc=org"
    assert user.username == "ana"
    assert user.display_name == "Ana García"
    assert user.email == "ana@example.org"
    assert user.attributes == {"departmentNumber": ["VENTAS"]}
    assert {g.name for g in user.groups} == {
        "analistas",
        "administradores",
        "comerciales",
        "direccion",  # anidado: direccion ⊃ comerciales ⊃ ana
    }
    assert user.in_group("cn=Direccion,ou=grupos,dc=example,dc=org")
    assert user.in_group("COMERCIALES")


def test_sin_grupos_anidados(ldap_server: LdapParams) -> None:
    user = LdapAuthenticator(_settings(ldap_server, nested_groups=False)).authenticate(
        "ana", "ana-pass"
    )

    assert user is not None
    assert {g.name for g in user.groups} == {"analistas", "administradores", "comerciales"}


def test_usuario_sin_grupos_ni_atributos(ldap_server: LdapParams) -> None:
    user = LdapAuthenticator(_settings(ldap_server)).authenticate("marta", "marta-pass")

    assert user is not None
    assert user.groups == frozenset()
    assert user.email is None
    assert user.attributes == {"departmentNumber": []}


@pytest.mark.parametrize(
    ("username", "password"),
    [
        ("ana", "incorrecta"),
        ("ana", ""),  # sería un bind anónimo
        ("nadie", "ana-pass"),
        ("*", "ana-pass"),
        ("ana)(uid=*", "ana-pass"),
        ("", "x"),
    ],
)
def test_credenciales_no_validas(ldap_server: LdapParams, username: str, password: str) -> None:
    assert LdapAuthenticator(_settings(ldap_server)).authenticate(username, password) is None


def test_bind_directo_con_starttls(ldap_server: LdapParams) -> None:
    """Grupos con la cuenta de servicio: las ACL no dejan al usuario buscar en el directorio."""
    settings = _settings(
        ldap_server,
        urls=[f"ldap://{ldap_server.host}:{ldap_server.port}"],
        start_tls=True,
        bind_mode="direct",
        user_dn_template="uid={username},ou=usuarios,dc=example,dc=org",
    )
    ldap = LdapAuthenticator(settings)

    user = ldap.authenticate("luis", "luis-pass")

    assert user is not None
    assert user.dn == "uid=luis,ou=usuarios,dc=example,dc=org"
    assert user.display_name == "Luis Pérez"
    assert user.attributes == {"departmentNumber": ["COMPRAS"]}
    assert {g.name for g in user.groups} == {"analistas"}
    assert ldap.authenticate("luis", "otra") is None


def test_bind_directo_sin_cuenta_de_servicio(ldap_server: LdapParams) -> None:
    """Sin cuenta de servicio los grupos se leen como el usuario (aquí las ACL no lo permiten)."""
    settings = _settings(
        ldap_server,
        bind_mode="direct",
        user_dn_template="uid={username},ou=usuarios,dc=example,dc=org",
        bind_dn=None,
        bind_password=None,
    )

    user = LdapAuthenticator(settings).authenticate("ana", "ana-pass")

    assert user is not None
    assert user.email == "ana@example.org"
    assert user.groups == frozenset()


def test_servidor_de_respaldo(ldap_server: LdapParams) -> None:
    assert ldap_server.tls_port is not None
    settings = _settings(
        ldap_server,
        urls=[
            f"ldaps://127.0.0.1:{_free_port()}",
            f"ldaps://{ldap_server.host}:{ldap_server.tls_port}",
        ],
        timeout_seconds=2,
    )

    assert LdapAuthenticator(settings).authenticate("ana", "ana-pass") is not None


def test_servidor_caido(ldap_server: LdapParams) -> None:
    settings = _settings(ldap_server, urls=[f"ldaps://127.0.0.1:{_free_port()}"], timeout_seconds=2)

    with pytest.raises(LdapUnavailableError):
        LdapAuthenticator(settings).authenticate("ana", "ana-pass")


def test_rechaza_certificado_de_ca_desconocida(ldap_server: LdapParams) -> None:
    """Sin la CA propia, el certificado del servidor no es de confianza."""
    with pytest.raises(LdapUnavailableError):
        LdapAuthenticator(_settings(ldap_server, ca_file=None)).authenticate("ana", "ana-pass")


def test_cuenta_de_servicio_rechazada(ldap_server: LdapParams) -> None:
    with pytest.raises(LdapUnavailableError):
        LdapAuthenticator(_settings(ldap_server, bind_password="mala")).authenticate(
            "ana", "ana-pass"
        )


class _Logs:
    """Sustituye al logger del módulo: el de structlog se cachea en el primer uso y
    ``capture_logs`` no lo ve si otra prueba ya lo ha usado."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def _log(self, event: str, **values: Any) -> None:
        self.events.append({"event": event, **values})

    info = warning = error = _log


def test_los_logs_distinguen_usuario_no_encontrado_de_contrasena(
    ldap_server: LdapParams, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Para diagnosticar un login fallido: filtro o base de búsqueda mal frente a contraseña."""
    logs = _Logs()
    monkeypatch.setattr(ldap_module, "log", logs)
    authenticator = LdapAuthenticator(_settings(ldap_server))
    assert authenticator.authenticate("nadie", "ana-pass") is None
    assert authenticator.authenticate("ana", "incorrecta") is None
    eventos = [e for e in logs.events if e["event"].startswith("ldap_")]
    assert [e["event"] for e in eventos] == [
        "ldap_usuario_no_encontrado",
        "ldap_credenciales_invalidas",
    ]
    assert eventos[0]["filtro"] == "(uid=nadie)"
    assert eventos[0]["base"] == f"ou=usuarios,{ldap_server.base_dn}"
    assert eventos[1]["dn"] == f"uid=ana,ou=usuarios,{ldap_server.base_dn}"
    assert "ana-pass" not in str(logs.events)
    assert "incorrecta" not in str(logs.events)
