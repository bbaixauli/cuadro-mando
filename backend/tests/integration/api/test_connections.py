from __future__ import annotations

import socket
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from cuadro_mando.connections import rotate_secrets
from cuadro_mando.crypto import SecretBox
from cuadro_mando.db.models import AuditEvent, DbCredential
from cuadro_mando.main import create_app
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.support.containers import DbParams
from tests.unit.api.conftest import make_settings

AddUser = Callable[..., int]
AddRole = Callable[..., int]

ENGINES = {"postgres": "postgresql", "mariadb": "mysql", "oracle": "oracle"}
CA_INVALIDA = "-----BEGIN CERTIFICATE-----\nno-es-un-certificado\n-----END CERTIFICATE-----\n"


@pytest.fixture
def admin(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    """``client`` con sesión de alguien que gestiona conexiones."""
    usuaria = add_user("dba")
    add_role("Administradores de conexiones", ["connections.manage"], users=[usuaria])
    login(client, "dba", USER_PASSWORD)
    return client


def _post(client: TestClient, url: str, **body: Any) -> dict[str, Any]:
    respuesta = client.post(url, json=body)
    assert respuesta.status_code == 201, respuesta.text
    data: dict[str, Any] = respuesta.json()
    return data


def _server(client: TestClient, db: DbParams, **extra: Any) -> dict[str, Any]:
    return _post(
        client,
        "/api/v1/db-servers",
        name=f"Servidor {db.engine}",
        engine=ENGINES[db.engine],
        host=db.host,
        port=db.port,
        database=db.database,
        **extra,
    )


def _credential(client: TestClient, db: DbParams, **extra: Any) -> dict[str, Any]:
    body = {"name": f"Credencial {db.engine}", "username": db.user, "password": db.password}
    return _post(client, "/api/v1/db-credentials", **(body | extra))


def _connection(client: TestClient, db: DbParams, **extra: Any) -> dict[str, Any]:
    server = _server(client, db)
    credential = _credential(client, db)
    body = {"name": f"Conexión {db.engine}", "server_id": server["id"]}
    return _post(
        client, "/api/v1/connections", **(body | {"credential_id": credential["id"]} | extra)
    )


def test_crud_de_servidores_credenciales_y_conexiones(
    admin: TestClient, postgres_db: DbParams
) -> None:
    conexion = _connection(admin, postgres_db, default_schema="public")

    assert conexion["server"]["engine"] == "postgresql"
    assert conexion["credential"]["username"] == postgres_db.user
    assert conexion["default_schema"] == "public"
    servidores = admin.get("/api/v1/db-servers").json()
    assert servidores[0]["connection_count"] == 1
    assert servidores[0]["insecure"] is False

    cambio = admin.patch(
        f"/api/v1/connections/{conexion['id']}", json={"is_active": False, "default_schema": None}
    ).json()
    assert (cambio["is_active"], cambio["default_schema"]) == (False, None)

    assert admin.delete(f"/api/v1/connections/{conexion['id']}").status_code == 204
    assert admin.get("/api/v1/connections").json() == []


def test_la_contrasena_se_guarda_cifrada_y_nunca_se_devuelve(
    admin: TestClient, postgres_db: DbParams, migrated_engine: Engine
) -> None:
    secreta = "Una-Contraseña-Muy-Secreta"
    creada = _credential(admin, postgres_db, password=secreta)

    respuestas = [
        admin.get("/api/v1/db-credentials").text,
        admin.patch(f"/api/v1/db-credentials/{creada['id']}", json={"name": "Otra"}).text,
        admin.get("/api/v1/audit/events").text,
    ]

    assert "password" not in creada
    assert all(secreta not in r for r in respuestas)
    with Session(migrated_engine) as db:
        guardada = db.scalars(select(DbCredential)).one().password_encrypted
        detalles = [str(e.detail) for e in db.scalars(select(AuditEvent))]
    assert guardada.startswith("v1.")
    assert secreta not in guardada
    assert all(secreta not in d for d in detalles)


@pytest.mark.parametrize("motor", ["postgres", "mariadb"])
def test_probar_conexion_guardada(
    admin: TestClient, motor: str, request: pytest.FixtureRequest, migrated_engine: Engine
) -> None:
    db: DbParams = request.getfixturevalue(f"{motor}_db")
    conexion = _connection(admin, db)

    resultado = admin.post(f"/api/v1/connections/{conexion['id']}/test").json()

    assert resultado["ok"] is True, resultado
    assert resultado["server_version"]
    assert resultado["error"] is None
    with Session(migrated_engine) as s:
        evento = s.scalars(select(AuditEvent).where(AuditEvent.action == "connection.test")).one()
    assert (evento.result, evento.object_name) == ("success", f"Conexión {motor}")


@pytest.mark.slow
def test_probar_conexion_oracle_con_esquema(admin: TestClient, oracle_db: DbParams) -> None:
    conexion = _connection(admin, oracle_db, default_schema=oracle_db.user.upper())

    resultado = admin.post(f"/api/v1/connections/{conexion['id']}/test").json()

    assert resultado["ok"] is True, resultado
    assert "Oracle" in resultado["server_version"]


def test_probar_con_contrasena_incorrecta_informa_del_error(
    admin: TestClient, postgres_db: DbParams, migrated_engine: Engine
) -> None:
    server = _server(admin, postgres_db)
    credential = _credential(admin, postgres_db, password="incorrecta")

    resultado = admin.post(
        "/api/v1/connections/test",
        json={"server_id": server["id"], "credential_id": credential["id"]},
    ).json()

    assert resultado["ok"] is False
    assert "password" in resultado["error"].lower() or "autentica" in resultado["error"].lower()
    with Session(migrated_engine) as s:
        evento = s.scalars(select(AuditEvent).where(AuditEvent.action == "connection.test")).one()
    assert evento.result == "failure"


def test_tls_verificado_contra_un_servidor_sin_tls_falla(
    admin: TestClient, postgres_db: DbParams
) -> None:
    conexion = _connection(admin, postgres_db)
    admin.patch(f"/api/v1/db-servers/{conexion['server']['id']}", json={"tls_mode": "verify"})

    resultado = admin.post(f"/api/v1/connections/{conexion['id']}/test").json()

    assert resultado["ok"] is False
    assert resultado["error"]


def test_nombres_repetidos_y_elementos_en_uso(admin: TestClient, postgres_db: DbParams) -> None:
    conexion = _connection(admin, postgres_db)

    repetido = admin.post(
        "/api/v1/db-credentials",
        json={"name": "CREDENCIAL POSTGRES", "username": "x", "password": "y"},
    )
    servidor_en_uso = admin.delete(f"/api/v1/db-servers/{conexion['server']['id']}")
    credencial_en_uso = admin.delete(f"/api/v1/db-credentials/{conexion['credential']['id']}")

    assert repetido.status_code == 409
    assert repetido.json()["error"]["code"] == "name_taken"
    assert servidor_en_uso.status_code == 409
    assert servidor_en_uso.json()["error"]["code"] == "in_use"
    assert credencial_en_uso.status_code == 409


def test_validaciones(admin: TestClient, postgres_db: DbParams) -> None:
    base = {"name": "S", "engine": "postgresql", "host": "db", "database": "x"}

    ca_mala = admin.post("/api/v1/db-servers", json=base | {"ca_cert": CA_INVALIDA})
    host_malo = admin.post("/api/v1/db-servers", json=base | {"host": "db; rm -rf"})
    puerto_por_defecto = admin.post("/api/v1/db-servers", json=base | {"engine": "oracle"})
    server = _server(admin, postgres_db)
    credential = _credential(admin, postgres_db)
    esquema_malo = admin.post(
        "/api/v1/connections",
        json={
            "name": "C",
            "server_id": server["id"],
            "credential_id": credential["id"],
            "default_schema": "public -c log_statement=all",
        },
    )

    assert ca_mala.status_code == 422
    assert host_malo.status_code == 422
    assert puerto_por_defecto.json()["port"] == 1521
    assert esquema_malo.status_code == 422


def test_require_queda_marcado_como_inseguro_y_auditado(
    admin: TestClient, postgres_db: DbParams, migrated_engine: Engine
) -> None:
    server = _server(admin, postgres_db, tls_mode="require")

    assert server["insecure"] is True
    with Session(migrated_engine) as db:
        evento = db.scalars(select(AuditEvent).where(AuditEvent.action == "db_server.create")).one()
    assert evento.detail is not None
    assert evento.detail["tls_mode"] == "require"


def test_permisos(
    client: TestClient, add_user: AddUser, add_role: AddRole, new_client: Callable[[], TestClient]
) -> None:
    admin = new_client()
    add_user("dba")
    add_role("DBA", ["connections.manage"], users=[add_user("dba2")])
    login(admin, "dba2", USER_PASSWORD)
    server = admin.post(
        "/api/v1/db-servers",
        json={"name": "S", "engine": "postgresql", "host": "db", "database": "x"},
    ).json()
    credential = admin.post(
        "/api/v1/db-credentials", json={"name": "C", "username": "u", "password": "p"}
    ).json()
    for activa in (True, False):
        admin.post(
            "/api/v1/connections",
            json={
                "name": f"Conexión {activa}",
                "server_id": server["id"],
                "credential_id": credential["id"],
                "is_active": activa,
            },
        )
    autor = add_user("autor")
    add_role("Autores", ["queries.create"], users=[autor])

    login(client, "dba", USER_PASSWORD)  # sin permisos
    assert client.get("/api/v1/connections").status_code == 403
    assert client.get("/api/v1/connections/available").status_code == 403
    login(client, "autor", USER_PASSWORD)
    assert client.get("/api/v1/connections").status_code == 403
    assert client.get("/api/v1/db-credentials").status_code == 403
    disponibles = client.get("/api/v1/connections/available").json()
    assert disponibles == [
        {
            "id": disponibles[0]["id"],
            "name": "Conexión True",
            "description": None,
            "engine": "postgresql",
            "default_schema": None,
        }
    ]


def test_sin_clave_maestra_no_se_crean_credenciales(
    internal_db: DbParams, clean_users: None, add_user: AddUser
) -> None:
    app: FastAPI = create_app(make_settings(database={"url": internal_db.sqlalchemy_url}))
    add_user("jefa", is_superuser=True)
    with TestClient(app) as client:
        login(client, "jefa", USER_PASSWORD)
        respuesta = client.post(
            "/api/v1/db-credentials", json={"name": "C", "username": "u", "password": "p"}
        )

    assert respuesta.status_code == 503
    assert respuesta.json()["error"]["code"] == "secrets_not_configured"


def test_rotacion_de_la_clave_maestra(
    admin: TestClient, postgres_db: DbParams, migrated_engine: Engine, app: FastAPI
) -> None:
    from cuadro_mando.config import SecretsSettings  # noqa: PLC0415
    from cuadro_mando.crypto import generate_key  # noqa: PLC0415
    from tests.integration.api.conftest import MASTER_KEY  # noqa: PLC0415

    conexion = _connection(admin, postgres_db)
    nueva = SecretBox.from_settings(
        SecretsSettings.model_validate({"master_key": generate_key(), "previous_keys": MASTER_KEY})
    )

    # Una credencial con clave SSH: se rotan la clave y su frase de paso (vacía, también cifrada).
    from cryptography.hazmat.primitives import serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: PLC0415

    from cuadro_mando.connections import private_key_of  # noqa: PLC0415

    pem = (
        ed25519.Ed25519PrivateKey.generate()
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.OpenSSH,
            serialization.NoEncryption(),
        )
        .decode()
    )
    clave = admin.post(
        "/api/v1/db-credentials",
        json={"name": "Clave", "kind": "ssh_key", "username": "u", "private_key": pem},
    )
    assert clave.status_code == 201, clave.text

    with Session(migrated_engine) as db, db.begin():
        assert rotate_secrets(db, nueva) == 3
    with Session(migrated_engine) as db, db.begin():
        assert rotate_secrets(db, nueva) == 0
        guardada = db.get(DbCredential, clave.json()["id"])
        assert guardada is not None
        assert private_key_of(nueva, guardada) == pem

    # La aplicación con la clave antigua ve que hay que rotar; con la nueva, la conexión funciona.
    assert all(c["needs_rotation"] for c in admin.get("/api/v1/db-credentials").json())
    app.state.secret_box = nueva
    assert not any(c["needs_rotation"] for c in admin.get("/api/v1/db-credentials").json())
    assert admin.post(f"/api/v1/connections/{conexion['id']}/test").json()["ok"] is True


def test_limites_por_conexion_y_pool(
    admin: TestClient, postgres_db: DbParams, migrated_engine: Engine, app: FastAPI
) -> None:
    from cuadro_mando.connections import pool_for, query_limits  # noqa: PLC0415
    from cuadro_mando.connectors.pool import ConnectionBusyError, ConnectionPool  # noqa: PLC0415
    from cuadro_mando.connectors.query import execute  # noqa: PLC0415
    from cuadro_mando.db.models import DbConnection  # noqa: PLC0415

    creada = _connection(admin, postgres_db, max_concurrency=1, max_rows=3)
    assert (creada["max_concurrency"], creada["max_rows"]) == (1, 3)
    assert creada["query_timeout_seconds"] is None

    settings = app.state.settings.connections
    with Session(migrated_engine) as db:
        conexion = db.get_one(DbConnection, creada["id"])
        pool = pool_for(app.state.pools, app.state.secret_box, conexion, settings)
        assert isinstance(pool, ConnectionPool)
        limites = query_limits(conexion, settings)
        with pool.connection() as conn:
            flujo = execute(
                conn, pool.params.engine, "SELECT generate_series(1, 10) AS n", limits=limites
            )
            assert flujo.table().num_rows == 3
            assert flujo.truncated
            pool.acquire_timeout = 0.1
            with pytest.raises(ConnectionBusyError), pool.connection():
                pass
        assert pool.idle == 1

    # Al modificar la conexión se descarta su pool.
    admin.patch(f"/api/v1/connections/{creada['id']}", json={"max_concurrency": 2})
    assert pool.idle == 0


def test_sid_solo_en_servidores_oracle(admin: TestClient, postgres_db: DbParams) -> None:
    oracle = _post(
        admin,
        "/api/v1/db-servers",
        name="Oracle por SID",
        engine="oracle",
        host="oracle.empresa.local",
        database="ORCL",
        use_sid=True,
    )
    assert (oracle["use_sid"], oracle["port"]) == (True, 1521)
    servicio = admin.patch(f"/api/v1/db-servers/{oracle['id']}", json={"use_sid": False}).json()
    assert servicio["use_sid"] is False

    # En otros motores no tiene sentido: se ignora.
    postgres = _server(admin, postgres_db)
    cambio = admin.patch(f"/api/v1/db-servers/{postgres['id']}", json={"use_sid": True}).json()
    assert cambio["use_sid"] is False


def test_oracle_inalcanzable_muestra_la_causa(admin: TestClient) -> None:
    """python-oracledb pone la causa en la segunda línea de DPY-6005: no se puede perder."""
    with socket.socket() as libre:
        libre.bind(("127.0.0.1", 0))
        puerto = libre.getsockname()[1]
    servidor = _post(
        admin,
        "/api/v1/db-servers",
        name="Oracle inalcanzable",
        engine="oracle",
        host="127.0.0.1",
        port=puerto,
        database="FREEPDB1",
    )
    credencial = _post(
        admin, "/api/v1/db-credentials", name="Oracle", username="u", password="clave-oracle"
    )
    conexion = _post(
        admin,
        "/api/v1/connections",
        name="Oracle inalcanzable",
        server_id=servidor["id"],
        credential_id=credencial["id"],
    )

    resultado = admin.post(f"/api/v1/connections/{conexion['id']}/test").json()

    assert resultado["ok"] is False
    # El paso TCP lo detecta antes que el driver, con un mensaje más claro.
    assert resultado["error"] == (
        f"Conexión rechazada en 127.0.0.1:{puerto}: no hay nada escuchando en ese puerto."
    )
    assert "host.docker.internal" in resultado["hint"]


def test_probar_servidor_por_pasos(admin: TestClient, postgres_db: DbParams) -> None:
    datos = {
        "engine": "postgresql",
        "host": postgres_db.host,
        "port": postgres_db.port,
        "database": postgres_db.database,
    }
    sin_guardar = admin.post("/api/v1/db-servers/test", json=datos).json()
    assert sin_guardar["ok"] is True
    # «localhost» en las pruebas: el paso DNS avisa de que es el propio contenedor.
    assert [(p["key"], p["status"]) for p in sin_guardar["steps"]][1:] == [
        ("tcp", "ok"),
        ("protocol", "ok"),
        ("tls", "skipped"),
    ]

    como_mysql = admin.post("/api/v1/db-servers/test", json={**datos, "engine": "mysql"}).json()
    assert como_mysql["ok"] is False
    protocolo = como_mysql["steps"][2]
    assert protocolo["status"] == "failed"
    assert "parece haber un servidor PostgreSQL" in protocolo["message"]
    assert protocolo["hint"]

    servidor = _server(admin, postgres_db)
    guardado = admin.post(f"/api/v1/db-servers/{servidor['id']}/test").json()
    assert guardado["ok"] is True


def test_probar_conexion_por_pasos_con_pista(admin: TestClient, postgres_db: DbParams) -> None:
    conexion = _connection(admin, postgres_db)
    admin.patch(
        f"/api/v1/db-credentials/{conexion['credential']['id']}", json={"password": "incorrecta"}
    )

    resultado = admin.post(f"/api/v1/connections/{conexion['id']}/test").json()

    assert resultado["ok"] is False
    assert resultado["hint"] == "Revisa la credencial."
    pasos = {p["key"]: p for p in resultado["steps"]}
    assert pasos["protocol"]["status"] == "ok"
    assert (pasos["auth"]["status"], pasos["auth"]["code"]) == ("failed", "28P01")
    assert pasos["read"]["status"] == "skipped"
