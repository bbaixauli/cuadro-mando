"""Diagnóstico de LDAP contra OpenLDAP (TLS con CA propia) del contenedor de pruebas."""

from __future__ import annotations

import socket

import pytest

from cuadro_mando.config import LdapSettings
from cuadro_mando.diagnostics import StepStatus
from cuadro_mando.diagnostics.ldap import LdapDiagnosis, diagnose_ldap
from tests.support.containers import LdapParams

pytestmark = pytest.mark.integration


def _settings(ldap: LdapParams, **overrides: object) -> LdapSettings:
    assert ldap.tls_port is not None
    values: dict[str, object] = {
        "enabled": True,
        "urls": [f"ldaps://{ldap.host}:{ldap.tls_port}"],
        "ca_file": ldap.ca_file,
        "bind_dn": ldap.bind_dn,
        "bind_password": ldap.bind_password,
        "user_search_base": f"ou=usuarios,{ldap.base_dn}",
        "group_search_base": f"ou=grupos,{ldap.base_dn}",
        "timeout_seconds": 3,
    } | overrides
    return LdapSettings.model_validate(values)


def _status(result: LdapDiagnosis) -> dict[str, StepStatus]:
    return {s.key: s.status for s in result.diagnosis.steps}


def _step(result: LdapDiagnosis, key: str) -> tuple[StepStatus, str, str | None, str | None]:
    step = next(s for s in result.diagnosis.steps if s.key == key)
    return step.status, step.message, step.hint, step.code


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_todo_correcto_con_usuario_contrasena_y_grupos(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(_settings(ldap_server), "Ana", "ana-pass")

    assert result.diagnosis.ok
    status = _status(result)
    assert list(status) == [
        "config",
        "dns",
        "tcp",
        "tls",
        "ldap",
        "service",
        "user_base",
        "users",
        "group_base",
        "group_filter",
        "user",
        "password",
        "groups",
    ]
    assert status["tls"] != StepStatus.FAILED  # certificado de prueba: puede caducar pronto
    assert status["password"] == StepStatus.OK
    assert "dc=example,dc=org" in _step(result, "ldap")[1]
    assert result.user is not None
    assert result.user.dn == "uid=ana,ou=usuarios,dc=example,dc=org"
    assert result.user.display_name == "Ana García"
    assert {g.name for g in result.user.groups} >= {"comerciales", "direccion"}


def test_sin_contrasena_solo_localiza_al_usuario(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(_settings(ldap_server), "luis")

    assert result.diagnosis.ok
    assert _step(result, "user")[1] == "uid=luis,ou=usuarios,dc=example,dc=org"
    assert _status(result)["password"] == StepStatus.SKIPPED
    assert result.user is not None
    assert {g.name for g in result.user.groups} == {"analistas"}


def test_contrasena_incorrecta(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(_settings(ldap_server), "ana", "mala")

    status, message, hint, code = _step(result, "password")
    assert status == StepStatus.FAILED
    assert "invalidCredentials" in message
    assert code == "LDAP-49"
    assert hint is not None
    assert _status(result)["groups"] == StepStatus.SKIPPED


def test_filtro_que_no_encuentra_sugiere_el_atributo(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(
        _settings(ldap_server, user_search_filter="(sAMAccountName={username})"), "ana"
    )

    status, _, hint, code = _step(result, "user")
    assert status == StepStatus.FAILED
    assert code == "LDAP-usuario"
    assert hint is not None
    assert "(uid={username})" in hint


def test_cuenta_de_servicio_rechazada(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(_settings(ldap_server, bind_password="mala"))

    status, _, _, code = _step(result, "service")
    assert status == StepStatus.FAILED
    assert code == "LDAP-49"
    assert _status(result)["user_base"] == StepStatus.SKIPPED


def test_base_de_usuarios_inexistente(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(
        _settings(ldap_server, user_search_base=f"ou=personas,{ldap_server.base_dn}")
    )

    status, _, hint, code = _step(result, "user_base")
    assert status == StepStatus.FAILED
    assert code == "LDAP-32"
    assert hint is not None
    assert "dc=example,dc=org" in hint


def test_sin_tls_avisa_de_contrasenas_en_claro(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(
        _settings(ldap_server, urls=[f"ldap://{ldap_server.host}:{ldap_server.port}"])
    )

    assert result.diagnosis.ok
    status, _, hint, _ = _step(result, "config")
    assert status == StepStatus.WARNING
    assert hint is not None
    assert "sin cifrar" in hint
    assert _status(result)["tls"] == StepStatus.SKIPPED


def test_start_tls(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(
        _settings(
            ldap_server, urls=[f"ldap://{ldap_server.host}:{ldap_server.port}"], start_tls=True
        ),
        "ana",
        "ana-pass",
    )

    assert result.diagnosis.ok
    status, message, _, _ = _step(result, "tls")
    assert status != StepStatus.FAILED
    assert "ldap.example.org" in message or "TLS" in message


def test_ca_desconocida(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(_settings(ldap_server, ca_file=None))

    status, _, hint, code = _step(result, "tls")
    assert status == StepStatus.FAILED
    assert code is not None
    assert code.startswith("TLS")
    assert hint is not None
    assert _status(result)["ldap"] == StepStatus.SKIPPED


def test_servidor_de_respaldo(ldap_server: LdapParams) -> None:
    assert ldap_server.tls_port is not None
    caido = f"ldaps://127.0.0.1:{_free_port()}"
    bueno = f"ldaps://{ldap_server.host}:{ldap_server.tls_port}"
    result = diagnose_ldap(_settings(ldap_server, urls=[caido, bueno]), "ana", "ana-pass")

    assert result.diagnosis.ok
    tcp_caido = next(s for s in result.diagnosis.steps if s.key.endswith(".tcp"))
    assert tcp_caido.status == StepStatus.WARNING
    assert tcp_caido.hint is not None
    assert bueno in tcp_caido.hint
    assert _status(result)["password"] == StepStatus.OK


def test_puerto_ldaps_con_esquema_ldap(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(
        _settings(ldap_server, urls=[f"ldap://{ldap_server.host}:{ldap_server.tls_port}"])
    )

    status, _, _, code = _step(result, "ldap")
    assert status == StepStatus.FAILED
    assert code == "PROTOCOLO"


def test_grupo_requerido(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(
        _settings(ldap_server, required_group="administradores"), "marta", "marta-pass"
    )

    status, _, _, code = _step(result, "required_group")
    assert status == StepStatus.FAILED
    assert code == "LDAP-grupo"
    status, _, hint, _ = _step(result, "groups")
    assert status == StepStatus.WARNING
    assert hint is not None


def test_modo_direct_sin_cuenta_de_servicio(ldap_server: LdapParams) -> None:
    settings = _settings(
        ldap_server,
        bind_mode="direct",
        user_dn_template=f"uid={{username}},ou=usuarios,{ldap_server.base_dn}",
        bind_dn=None,
        bind_password=None,
    )

    result = diagnose_ldap(settings, "ana", "ana-pass")

    assert result.diagnosis.ok
    status = _status(result)
    assert status["service"] == StepStatus.SKIPPED
    assert status["password"] == StepStatus.OK
    assert result.user is not None
    assert result.user.email == "ana@example.org"
    # Las ACL del servidor de pruebas no dejan al usuario leer los grupos: se avisa.
    status_groups, _, hint, _ = _step(result, "groups")
    assert status_groups == StepStatus.WARNING
    assert hint is not None
    assert "cuenta de servicio" in hint


def test_configuracion_sin_servidores() -> None:
    result = diagnose_ldap(LdapSettings(enabled=False, urls=[]))

    assert not result.diagnosis.ok
    assert _status(result) == {
        "config": StepStatus.FAILED,
        "service": StepStatus.SKIPPED,
        "user_base": StepStatus.SKIPPED,
        "users": StepStatus.SKIPPED,
    }


def test_sin_usuario_revisa_filtros_atributos_y_grupos_configurados(
    ldap_server: LdapParams,
) -> None:
    result = diagnose_ldap(
        _settings(ldap_server, extra_attributes=["employeeNumber"]),
        role_groups={"comerciales": ["Ventas"], "no-existe": ["Fantasma"]},
    )

    assert result.diagnosis.ok
    status, message, hint, _ = _step(result, "users")
    assert status == StepStatus.WARNING  # nadie tiene employeeNumber
    assert "uid=" in message
    assert hint is not None
    assert "employeeNumber" in hint
    assert _status(result)["group_filter"] == StepStatus.OK
    status, message, hint, _ = _step(result, "known_groups")
    assert status == StepStatus.WARNING
    assert message == "Existen 1 de 2."
    assert hint is not None
    assert "«no-existe» (rol «Fantasma»)" in hint


def test_grupo_requerido_que_no_existe(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(_settings(ldap_server, required_group="no-existe"))

    status, _, _, code = _step(result, "known_groups")
    assert status == StepStatus.FAILED
    assert code == "LDAP-grupo"


def test_grupo_requerido_por_dn(ldap_server: LdapParams) -> None:
    dn = f"cn=comerciales,ou=grupos,{ldap_server.base_dn}"
    result = diagnose_ldap(_settings(ldap_server, required_group=dn))

    assert _status(result)["known_groups"] == StepStatus.OK


def test_filtro_de_usuarios_no_valido(ldap_server: LdapParams) -> None:
    result = diagnose_ldap(_settings(ldap_server, user_search_filter="(uid={username}"))

    status, _, _, code = _step(result, "users")
    assert status == StepStatus.FAILED
    assert code == "LDAP-filtro"
