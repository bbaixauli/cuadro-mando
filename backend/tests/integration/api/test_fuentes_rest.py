"""Fuentes REST con un servidor HTTP simulado: alta, prueba, vista previa, snapshot, CA, proxy."""

from __future__ import annotations

import datetime as dt
import ipaddress
import json
import ssl
import threading
import urllib.request
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from cuadro_mando.db.models import SnapshotStatus
from tests.integration.api.conftest import USER_PASSWORD, login
from tests.integration.api.test_datasets import _dataset_id, _materialize

TOKEN = "secreto-123"
PROVINCIAS = ["Valencia", "Alicante", "Castellón"]
VENTAS: list[dict[str, Any]] = [
    {
        "id": i,
        "provincia": PROVINCIAS[i % 3],
        "importe": i * 1.5,
        "fecha": f"2026-01-{1 + i % 28:02d}",
    }
    for i in range(1, 26)
]


class Api(BaseHTTPRequestHandler):
    """Servicio simulado: ventas paginadas con token Bearer y un endpoint de estado."""

    def log_message(self, *_: Any) -> None:  # sin ruido en la salida de las pruebas
        pass

    def _send(self, status: int, body: Any = None) -> None:
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if url.path == "/api/estado":
            self._send(200, {"ok": True})
            return
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._send(401, {"error": "token no válido"})
            return
        if url.path == "/api/ventas":
            desde = query.get("desde", ["0000"])[0]
            filas = [v for v in VENTAS if v["fecha"] >= desde]
            page, size = int(query["page"][0]), int(query["size"][0])
            self._send(200, {"items": filas[(page - 1) * size : page * size], "total": len(filas)})
            return
        self._send(404, {"error": "no existe"})


@pytest.fixture
def api() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/api"
    server.shutdown()
    server.server_close()


def _cert(tmp_path: Path) -> tuple[str, ssl.SSLContext]:
    """CA propia y certificado del servidor para 127.0.0.1 firmado por ella."""
    now = dt.datetime.now(dt.UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CA de pruebas")])
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=True,
                crl_sign=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")]))
        .issuer_name(ca_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / "servidor.crt", tmp_path / "servidor.key"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    return ca.public_bytes(serialization.Encoding.PEM).decode(), context


@pytest.fixture
def api_tls(tmp_path: Path) -> Iterator[tuple[str, str]]:
    ca, context = _cert(tmp_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"https://127.0.0.1:{server.server_address[1]}/api", ca
    server.shutdown()
    server.server_close()


class Proxy(BaseHTTPRequestHandler):
    """Proxy HTTP mínimo: reenvía la petición (URL absoluta) y apunta qué ha pasado por él."""

    seen: list[str] = []  # noqa: RUF012 (compartida entre peticiones a propósito)

    def log_message(self, *_: Any) -> None:
        pass

    def do_GET(self) -> None:
        Proxy.seen.append(self.path)
        headers = {
            k: v for k, v in self.headers.items() if k.lower() not in {"host", "proxy-connection"}
        }
        request = urllib.request.Request(self.path, headers=headers)  # noqa: S310 (URL de la prueba)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=5) as response:
                status, body = response.status, response.read()
        except urllib.error.HTTPError as exc:
            status, body = exc.code, exc.read()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def proxy() -> Iterator[str]:
    Proxy.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


AddUser = Callable[..., int]
AddRole = Callable[..., int]


@pytest.fixture
def admin(client: TestClient, add_user: AddUser, add_role: AddRole) -> TestClient:
    """Administra las conexiones y crea consultas."""
    usuario = add_user("integradora")
    add_role("Integración", ["connections.manage", "queries.create"], users=[usuario])
    login(client, "integradora", USER_PASSWORD)
    return client


def _post(client: TestClient, url: str, body: dict[str, Any], status: int = 201) -> dict[str, Any]:
    respuesta = client.post(url, json=body)
    assert respuesta.status_code == status, respuesta.text
    datos: dict[str, Any] = respuesta.json()
    return datos


def _fuente(
    client: TestClient, base_url: str, *, name: str = "API de ventas", **extra: Any
) -> dict[str, Any]:
    servidor = _post(
        client,
        "/api/v1/db-servers",
        {
            "name": name,
            "engine": "rest",
            "base_url": base_url,
            "rest": {"auth": "bearer", "check_path": "ventas?page=1&size=1"}
            | extra.pop("rest", {}),
        }
        | extra,
    )
    credencial = _post(
        client,
        "/api/v1/db-credentials",
        {"name": f"Token {name}", "username": "token", "password": TOKEN},
    )
    return _post(
        client,
        "/api/v1/connections",
        {"name": name, "server_id": servidor["id"], "credential_id": credencial["id"]},
    )


PETICION = {
    "path": "ventas",
    "query": {"desde": "{desde}"},
    "records_path": "items",
    "pagination": {"type": "page", "size_param": "size", "page_size": 10},
    "columns": [
        {"name": "id", "path": "id", "type": "integer"},
        {"name": "provincia", "path": "provincia"},
        {"name": "importe", "path": "importe", "type": "number"},
        {"name": "fecha", "path": "fecha", "type": "date"},
    ],
}


def test_alta_prueba_vista_previa_y_snapshot(
    app: FastAPI, migrated_engine: Engine, admin: TestClient, api: str
) -> None:
    # La prueba del servidor (sin credencial) basta con que responda.
    servidor = admin.post(
        "/api/v1/db-servers/test",
        json={
            "engine": "rest",
            "base_url": api,
            "rest": {"auth": "bearer", "check_path": "ventas"},
        },
    )
    assert servidor.status_code == 200, servidor.text
    assert servidor.json()["steps"][-1]["status"] == "warning"  # 401: pide credenciales

    conexion = _fuente(admin, api)
    assert conexion["server"]["engine"] == "rest"
    assert conexion["server"]["base_url"] == api
    assert conexion["server"]["host"] == "127.0.0.1"
    prueba = admin.post(f"/api/v1/connections/{conexion['id']}/test").json()
    assert prueba["ok"] is True, prueba
    assert prueba["server_version"] == "HTTP 200"

    # Una fuente REST no tiene esquema ni admite el asistente de SQL.
    assert admin.get(f"/api/v1/connections/{conexion['id']}/schemas").status_code == 422

    cuerpo = {
        "name": "Ventas por API",
        "connection_id": conexion["id"],
        "sql": json.dumps(PETICION),
        "parameters": [{"name": "desde", "type": "date", "default": "2026-01-10"}],
    }
    sin_declarar = admin.post("/api/v1/queries", json=cuerpo | {"parameters": []})
    assert sin_declarar.status_code == 422
    assert sin_declarar.json()["error"]["code"] == "undeclared_parameters"
    mala = admin.post("/api/v1/queries", json=cuerpo | {"sql": '{"metodo": 1}'})
    assert mala.status_code == 422

    vista = admin.post(
        "/api/v1/queries/preview",
        json={k: cuerpo[k] for k in ("connection_id", "sql", "parameters")} | {"limit": 5},
    )
    assert vista.status_code == 200, vista.text
    assert [c["name"] for c in vista.json()["columns"]] == ["id", "provincia", "importe", "fecha"]
    assert [c["type"] for c in vista.json()["columns"]] == ["integer", "string", "number", "date"]
    assert vista.json()["row_count"] == 5
    assert vista.json()["truncated"] is True

    consulta = _post(admin, "/api/v1/queries", cuerpo)
    snapshot = _materialize(app, migrated_engine, consulta["id"])
    assert snapshot.status == SnapshotStatus.SUCCESS, snapshot.error
    esperadas = [v for v in VENTAS if v["fecha"] >= "2026-01-10"]
    assert snapshot.row_count == len(esperadas)

    dataset = _dataset_id(admin, consulta["id"])
    por_provincia = admin.post(
        f"/api/v1/datasets/{dataset}/query",
        json={"group_by": ["provincia"], "aggregates": [{"func": "count", "alias": "n"}]},
    ).json()
    assert sum(f[1] for f in por_provincia["rows"]) == len(esperadas)


def test_errores_de_la_fuente_y_credencial(
    app: FastAPI, migrated_engine: Engine, admin: TestClient, api: str
) -> None:
    conexion = _fuente(admin, api)
    # Credencial con otro token: la prueba y la vista previa lo explican.
    otra = _post(
        admin, "/api/v1/db-credentials", {"name": "Mala", "username": "token", "password": "x"}
    )
    admin.patch(f"/api/v1/connections/{conexion['id']}", json={"credential_id": otra["id"]})
    prueba = admin.post(f"/api/v1/connections/{conexion['id']}/test").json()
    assert prueba["ok"] is False
    assert "401" in prueba["error"]
    vista = admin.post(
        "/api/v1/queries/preview",
        json={
            "connection_id": conexion["id"],
            "sql": json.dumps({"path": "estado"}),
            "parameters": [],
        },
    )
    assert vista.status_code == 200  # /estado no pide token
    vista = admin.post(
        "/api/v1/queries/preview",
        json={
            "connection_id": conexion["id"],
            "sql": json.dumps({"path": "ventas"}),
            "parameters": [],
        },
    )
    assert vista.status_code == 502
    assert vista.json()["error"]["message"].startswith(
        "Error de la fuente REST: La fuente respondió 401"
    )

    # Sin credencial solo si la fuente no tiene autenticación.
    sin = admin.patch(f"/api/v1/connections/{conexion['id']}", json={"credential_id": None})
    assert sin.status_code == 409
    assert sin.json()["error"]["code"] == "credential_required"
    publica = admin.post(
        "/api/v1/db-servers", json={"name": "Pública", "engine": "rest", "base_url": api}
    ).json()
    abierta = _post(admin, "/api/v1/connections", {"name": "Pública", "server_id": publica["id"]})
    assert abierta["credential"] is None


def test_validacion_de_los_servidores_rest(admin: TestClient) -> None:
    def crear(**cuerpo: Any) -> int:
        return admin.post(
            "/api/v1/db-servers", json={"name": "X", "engine": "rest"} | cuerpo
        ).status_code

    assert crear() == 422  # sin URL
    assert crear(base_url="ftp://x.test") == 422
    assert crear(base_url="https://usuario:clave@x.test") == 422
    assert crear(base_url="https://x.test", rest={"auth": "oauth2"}) == 422
    assert crear(base_url="https://x.test", rest={"auth": "api_key"}) == 422
    ok = admin.post(
        "/api/v1/db-servers", json={"name": "Y", "engine": "rest", "base_url": "https://x.test/v1"}
    ).json()
    assert (ok["host"], ok["port"], ok["tls_mode"]) == ("x.test", 443, "verify")
    # Una BBDD sigue necesitando host y BBDD.
    assert (
        admin.post("/api/v1/db-servers", json={"name": "Z", "engine": "postgresql"}).status_code
        == 422
    )


def test_ca_propia_de_la_fuente(admin: TestClient, api_tls: tuple[str, str]) -> None:
    url, ca = api_tls
    sin_ca = _fuente(admin, url, name="Sin CA")
    prueba = admin.post(f"/api/v1/connections/{sin_ca['id']}/test").json()
    assert prueba["ok"] is False
    assert "certificado" in (prueba["hint"] or "")

    con_ca = _fuente(admin, url, name="Con CA", ca_cert=ca)
    prueba = admin.post(f"/api/v1/connections/{con_ca['id']}/test").json()
    assert prueba["ok"] is True, prueba


def test_proxy_de_la_fuente(admin: TestClient, api: str, proxy: str) -> None:
    conexion = _fuente(admin, api, rest={"proxy": proxy})
    vista = admin.post(
        "/api/v1/queries/preview",
        json={
            "connection_id": conexion["id"],
            "sql": json.dumps(
                {"path": "ventas", "query": {"page": "1", "size": "3"}, "records_path": "items"}
            ),
            "parameters": [],
        },
    )
    assert vista.status_code == 200, vista.text
    assert vista.json()["row_count"] == 3
    assert any("/api/ventas" in p for p in Proxy.seen)
