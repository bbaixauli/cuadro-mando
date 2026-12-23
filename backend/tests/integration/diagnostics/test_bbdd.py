"""Diagnóstico por pasos de servidores y conexiones contra BBDD reales (contenedores)."""

from __future__ import annotations

import os
import socket
from dataclasses import replace
from pathlib import Path

import pytest

from cuadro_mando.connectors import ConnectionParams
from cuadro_mando.db.models import ServerEngine, TlsMode
from cuadro_mando.diagnostics import Diagnosis, StepStatus
from cuadro_mando.diagnostics.databases import diagnose_connection, diagnose_server
from tests.support.containers import DbParams, TlsDbParams
from tests.support.tls import create_server_cert

pytestmark = pytest.mark.integration

ENGINES = {"postgres": ServerEngine.POSTGRESQL, "mariadb": ServerEngine.MYSQL}
TIMEOUT = 5


def _params(db: DbParams, **extra: object) -> ConnectionParams:
    params = ConnectionParams(
        engine=ENGINES.get(db.engine, ServerEngine.ORACLE),
        host=db.host,
        port=db.port,
        database=db.database,
        username=db.user,
        password=db.password,
        timeout_seconds=TIMEOUT,
    )
    return replace(params, **extra)  # type: ignore[arg-type]


def _estados(diagnosis: Diagnosis) -> dict[str, StepStatus]:
    return {s.key: s.status for s in diagnosis.steps}


def _paso(diagnosis: Diagnosis, key: str) -> tuple[StepStatus, str, str | None, str | None]:
    step = next(s for s in diagnosis.steps if s.key == key)
    return step.status, step.message, step.hint, step.code


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# --- Red -----------------------------------------------------------------------------------


def test_nombre_que_no_resuelve() -> None:
    params = ConnectionParams(
        ServerEngine.POSTGRESQL, "no-existe.invalid", 5432, "x", "", "", timeout_seconds=TIMEOUT
    )
    diagnosis = diagnose_server(params, TIMEOUT)
    assert _estados(diagnosis) == {
        "dns": StepStatus.FAILED,
        "tcp": StepStatus.SKIPPED,
        "protocol": StepStatus.SKIPPED,
        "tls": StepStatus.SKIPPED,
    }
    _estado, mensaje, pista, codigo = _paso(diagnosis, "dns")
    assert mensaje.startswith("No se resuelve «no-existe.invalid»")
    assert pista
    assert "IP" in pista
    assert codigo == "DNS"


def test_puerto_cerrado_en_localhost_avisa_del_contenedor() -> None:
    params = ConnectionParams(
        ServerEngine.ORACLE, "localhost", _puerto_libre(), "x", "", "", timeout_seconds=TIMEOUT
    )
    diagnosis = diagnose_server(params, TIMEOUT)
    assert _paso(diagnosis, "dns")[0] == StepStatus.WARNING
    estado, mensaje, pista, codigo = _paso(diagnosis, "tcp")
    assert estado == StepStatus.FAILED
    assert "no hay nada escuchando" in mensaje
    assert pista
    assert "host.docker.internal" in pista
    assert codigo == "TCP-rechazada"
    assert _paso(diagnosis, "protocol")[0] == StepStatus.SKIPPED


# --- PostgreSQL ----------------------------------------------------------------------------


def test_postgresql_servidor_y_conexion(postgres_db: DbParams) -> None:
    servidor = diagnose_server(_params(postgres_db), TIMEOUT)
    assert servidor.ok
    assert _paso(servidor, "protocol")[1].startswith("PostgreSQL responde")
    assert _paso(servidor, "tls") == (StepStatus.SKIPPED, "Sin TLS.", None, None)

    conexion, version = diagnose_connection(_params(postgres_db, schema="public"), TIMEOUT)
    assert conexion.ok, conexion.failure
    assert version
    assert version.startswith("PostgreSQL")
    assert [s.key for s in conexion.steps] == [
        "dns",
        "tcp",
        "protocol",
        "tls",
        "auth",
        "schema",
        "read",
    ]
    assert _paso(conexion, "schema")[1] == "El esquema «public» existe."


def test_postgresql_errores_de_conexion(postgres_db: DbParams) -> None:
    mala, _ = diagnose_connection(_params(postgres_db, password="incorrecta"), TIMEOUT)
    estado, _mensaje, pista, codigo = _paso(mala, "auth")
    assert (estado, codigo) == (StepStatus.FAILED, "28P01")
    assert pista == "Revisa la credencial."
    assert _paso(mala, "schema")[0] == StepStatus.SKIPPED

    sin_esquema, _ = diagnose_connection(_params(postgres_db, schema="no_existe"), TIMEOUT)
    estado, mensaje, _pista, codigo = _paso(sin_esquema, "schema")
    assert (estado, codigo) == (StepStatus.FAILED, "ESQUEMA")
    assert "«no_existe» no existe" in mensaje

    sin_bd, _ = diagnose_connection(_params(postgres_db, database="no_existe"), TIMEOUT)
    assert _paso(sin_bd, "auth")[3] == "3D000"


def test_postgresql_tls_pedido_a_un_servidor_sin_tls(postgres_db: DbParams) -> None:
    diagnosis = diagnose_server(_params(postgres_db, tls_mode=TlsMode.VERIFY), TIMEOUT)
    estado, mensaje, pista, _codigo = _paso(diagnosis, "protocol")
    assert estado == StepStatus.FAILED
    assert mensaje == "PostgreSQL responde, pero no tiene TLS activado."
    assert pista
    assert "Sin TLS" in pista
    assert _paso(diagnosis, "tls")[0] == StepStatus.SKIPPED


def test_postgresql_tls(postgres_tls: TlsDbParams, tmp_path: Path) -> None:
    ca = postgres_tls.ca_file.read_text()
    params = _params(postgres_tls.db, host=postgres_tls.hostname, tls_mode=TlsMode.VERIFY)

    bien = diagnose_server(replace(params, ca_cert=ca), TIMEOUT)
    assert bien.ok, bien.failure
    estado, mensaje, _pista, _codigo = _paso(bien, "tls")
    assert estado != StepStatus.FAILED  # aviso si el certificado de prueba caduca pronto
    assert "Certificado de «" in mensaje

    otra = create_server_cert(tmp_path, ["localhost"]).ca_file.read_text()
    mal = diagnose_server(replace(params, ca_cert=otra), TIMEOUT)
    estado, mensaje, pista, codigo = _paso(mal, "tls")
    assert estado == StepStatus.FAILED
    assert codigo in {"TLS-CA", "TLS-autofirmado"}
    assert "emitido por" in mensaje  # se muestra el certificado aunque no se confíe en él
    assert pista
    assert "CA" in pista
    tls_step = next(s for s in mal.steps if s.key == "tls")
    assert tls_step.detail["issuer"]

    sin_verificar = diagnose_server(replace(params, tls_mode=TlsMode.REQUIRE), TIMEOUT)
    assert sin_verificar.ok
    assert _paso(sin_verificar, "tls")[0] == StepStatus.WARNING


# --- MariaDB -------------------------------------------------------------------------------


def test_mariadb_servidor_y_conexion(mariadb_db: DbParams) -> None:
    servidor = diagnose_server(_params(mariadb_db), TIMEOUT)
    assert servidor.ok, servidor.failure
    assert _paso(servidor, "protocol")[1].startswith("MariaDB ")

    mala, _ = diagnose_connection(_params(mariadb_db, password="incorrecta"), TIMEOUT)
    assert _paso(mala, "auth")[3] == "1045"

    bien, version = diagnose_connection(_params(mariadb_db), TIMEOUT)
    assert bien.ok, bien.failure
    assert version


def test_motor_equivocado_dice_que_hay_en_el_puerto(
    postgres_db: DbParams, mariadb_db: DbParams
) -> None:
    mysql_en_postgres = diagnose_server(_params(postgres_db, engine=ServerEngine.MYSQL), TIMEOUT)
    estado, mensaje, pista, codigo = _paso(mysql_en_postgres, "protocol")
    assert (estado, codigo) == (StepStatus.FAILED, "PROTOCOLO")
    assert "No responde como MariaDB / MySQL" in mensaje
    assert "parece haber un servidor PostgreSQL" in mensaje
    assert pista
    assert "3306" in pista

    postgres_en_mariadb = diagnose_server(
        _params(mariadb_db, engine=ServerEngine.POSTGRESQL), TIMEOUT
    )
    estado, mensaje, _pista, _codigo = _paso(postgres_en_mariadb, "protocol")
    assert estado == StepStatus.FAILED
    assert "parece haber un servidor MySQL/MariaDB" in mensaje


# --- Oracle --------------------------------------------------------------------------------

solo_contenedor = pytest.mark.skipif(
    bool(os.environ.get("TEST_ORACLE_URL")), reason="usa el SID y los servicios del contenedor"
)


@solo_contenedor
@pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")
def test_oracle_servicio_o_sid(oracle_db: DbParams) -> None:
    servicio = diagnose_server(_params(oracle_db), TIMEOUT)
    assert servicio.ok, servicio.failure
    assert "el servicio «FREEPDB1» existe" in _paso(servicio, "protocol")[1]

    sid = diagnose_server(_params(oracle_db, database="FREE", use_sid=True), TIMEOUT)
    assert sid.ok, sid.failure
    assert "el SID «FREE» existe" in _paso(sid, "protocol")[1]

    # El caso real: un servicio indicado como SID (y al revés) se detecta y se sugiere.
    al_reves = diagnose_server(_params(oracle_db, use_sid=True), TIMEOUT)
    estado, mensaje, pista, _codigo = _paso(al_reves, "protocol")
    assert estado == StepStatus.FAILED
    assert mensaje == "«FREEPDB1» no es un SID de este servidor, pero sí un nombre de servicio."
    assert pista == "Elige «Conectar por: Nombre de servicio» en el servidor."

    inexistente = diagnose_server(_params(oracle_db, database="NO_EXISTE"), TIMEOUT)
    estado, mensaje, pista, codigo = _paso(inexistente, "protocol")
    assert estado == StepStatus.FAILED
    assert "tampoco como SID" in mensaje
    assert codigo == "ORA-12514"
    assert pista
    assert "SID" in pista


@solo_contenedor
def test_oracle_conexion(oracle_db: DbParams) -> None:
    mala, _ = diagnose_connection(_params(oracle_db, password="incorrecta"), TIMEOUT)
    assert _paso(mala, "protocol")[0] == StepStatus.OK
    estado, _mensaje, pista, codigo = _paso(mala, "auth")
    assert (estado, codigo) == (StepStatus.FAILED, "ORA-01017")
    assert pista
    assert "mayúsculas" in pista

    sin_esquema, _ = diagnose_connection(_params(oracle_db, schema="NO_EXISTE"), TIMEOUT)
    assert _paso(sin_esquema, "auth")[0] == StepStatus.OK
    assert _paso(sin_esquema, "schema")[3] == "ESQUEMA"

    bien, version = diagnose_connection(_params(oracle_db, schema="test"), TIMEOUT)
    assert bien.ok, bien.failure
    assert version
    assert "Oracle" in version


def test_oracle_en_el_puerto_de_postgresql(postgres_db: DbParams) -> None:
    diagnosis = diagnose_server(_params(postgres_db, engine=ServerEngine.ORACLE), TIMEOUT)
    estado, mensaje, _pista, _codigo = _paso(diagnosis, "protocol")
    assert estado == StepStatus.FAILED
    assert "No responde como Oracle" in mensaje
    assert "PostgreSQL" in mensaje
