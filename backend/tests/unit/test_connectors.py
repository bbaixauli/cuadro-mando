from __future__ import annotations

import ssl

from cuadro_mando.connectors import ConnectionParams, ssl_context
from cuadro_mando.db.models import ServerEngine, TlsMode
from cuadro_mando.diagnostics.databases import probe_connection


def test_sin_tls_no_hay_contexto() -> None:
    assert ssl_context(TlsMode.DISABLE, None) is None


def test_require_cifra_sin_verificar() -> None:
    context = ssl_context(TlsMode.REQUIRE, None)

    assert context is not None
    assert context.verify_mode == ssl.CERT_NONE
    assert not context.check_hostname


def test_verify_comprueba_certificado_y_nombre() -> None:
    context = ssl_context(TlsMode.VERIFY, None)

    assert context is not None
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname


def test_repr_no_muestra_la_contrasena() -> None:
    params = ConnectionParams(
        engine=ServerEngine.POSTGRESQL,
        host="db",
        port=5432,
        database="ventas",
        username="lector",
        password="muy-secreta",
    )

    assert "muy-secreta" not in repr(params)
    assert "lector@db:5432/ventas" in repr(params)


def test_fallo_de_conexion_devuelve_el_error() -> None:
    params = ConnectionParams(
        engine=ServerEngine.MYSQL,
        host="127.0.0.1",
        port=1,  # nada escucha aquí
        database="x",
        username="x",
        password="x",
        timeout_seconds=2,
    )

    resultado = probe_connection(params)

    assert not resultado.ok
    assert resultado.error
    assert resultado.server_version is None
