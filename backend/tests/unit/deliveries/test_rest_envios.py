"""Envíos a servicios REST (#100): dirección, opciones, subida y prueba (servicio simulado)."""

from __future__ import annotations

import socket
from collections.abc import Iterator
from pathlib import Path

import pytest

from cuadro_mando.connectors.rest import RestAuth
from cuadro_mando.db.models import CredentialKind, DbCredential, DeliveryKind
from cuadro_mando.deliveries.rest import (
    RestAddress,
    RestTarget,
    RestTargetError,
    diagnose,
    probe_url,
    upload,
)
from cuadro_mando.deliveries.targets import check_credential, check_target, needs_credential
from cuadro_mando.diagnostics import StepStatus
from tests.support.receiver import CLIENT, TOKEN, Receiver, receiver
from tests.support.tls import create_server_cert


@pytest.fixture
def servicio() -> Iterator[Receiver]:
    with receiver() as r:
        yield r


@pytest.fixture
def fichero(tmp_path: Path) -> Path:
    path = tmp_path / "ventas.csv"
    path.write_text("provincia;total\nValencia;3\n", encoding="utf-8")
    return path


def _destino(url: str, **kwargs: object) -> RestTarget:
    return RestTarget(RestAddress.parse(url), timeout=5, **kwargs)  # type: ignore[arg-type]


def test_direcciones() -> None:
    a = RestAddress.parse(" https://api.empresa.es/v1/ficheros?origen=cuadro ")
    assert (a.scheme, a.host, a.port) == ("https", "api.empresa.es", 443)
    assert a.origin == "https://api.empresa.es"
    assert str(a) == "https://api.empresa.es/v1/ficheros?origen=cuadro"
    assert RestAddress.parse("http://h:8080/x").port == 8080
    for mal in ("ftp://h/x", "https:///x", "https://u:p@h/x", "https://h/x#a", "h/x"):
        with pytest.raises(ValueError, match=r"URL|puerto"):
            RestAddress.parse(mal)
    assert probe_url(a, "/salud") == "https://api.empresa.es/salud"
    assert probe_url(a, None) is None
    for mal in ("salud", "//otro/salud"):
        with pytest.raises(ValueError, match="empieza por /"):
            probe_url(a, mal)


def test_opciones() -> None:
    address, opciones = check_target(DeliveryKind.REST, "https://h/subir", {})
    assert address == "https://h/subir"
    assert opciones["method"] == "POST"
    assert opciones["body"] == "multipart"
    assert opciones["field_name"] == "file"
    assert opciones["auth"] == RestAuth.NONE
    assert opciones["timeout_seconds"] == 120
    with pytest.raises(ValueError, match="URL del token"):
        check_target(DeliveryKind.REST, "https://h/x", {"auth": "oauth2"})
    with pytest.raises(ValueError, match="cabecera no válido"):
        check_target(DeliveryKind.REST, "https://h/x", {"headers": {"Mal nombre": "x"}})
    with pytest.raises(ValueError, match="empieza por /"):
        check_target(DeliveryKind.REST, "https://h/x", {"test_path": "salud"})
    with pytest.raises(ValueError, match="method"):
        check_target(DeliveryKind.REST, "https://h/x", {"method": "DELETE"})


def test_credencial_opcional_sin_autenticacion() -> None:
    assert not needs_credential(DeliveryKind.REST, {"auth": "none"})
    assert needs_credential(DeliveryKind.REST, {"auth": "bearer"})
    assert needs_credential(DeliveryKind.SMB, {})
    check_credential(DeliveryKind.REST, None, {"auth": "none"})
    with pytest.raises(ValueError, match="Elige la credencial"):
        check_credential(DeliveryKind.REST, None, {"auth": "basic"})
    with pytest.raises(ValueError, match="Elige la credencial"):
        check_credential(DeliveryKind.SFTP, None, {})
    clave = DbCredential(name="Clave", kind=CredentialKind.SSH_KEY, username="u")
    with pytest.raises(ValueError, match="solo sirve para destinos SFTP"):
        check_credential(DeliveryKind.REST, clave, {"auth": "basic"})


def test_sube_en_multipart(servicio: Receiver, fichero: Path) -> None:
    donde = upload(_destino(f"{servicio.url}/api/ficheros?origen=cuadro"), fichero, "ventas.csv")
    assert donde == f"POST {servicio.url}/api/ficheros?origen=cuadro → 201"
    recibido = servicio.last
    assert (recibido.method, recibido.path) == ("POST", "/api/ficheros?origen=cuadro")
    assert recibido.headers["Content-Type"].startswith("multipart/form-data; boundary=")
    assert b'name="file"; filename="ventas.csv"' in recibido.body
    assert b"Content-Type: text/csv; charset=utf-8" in recibido.body
    assert b"Valencia;3" in recibido.body


def test_sube_como_cuerpo_con_put(servicio: Receiver, tmp_path: Path) -> None:
    datos = tmp_path / "x.xlsx"
    datos.write_bytes(b"PK\x03\x04excel")
    destino = _destino(
        f"{servicio.url}/subidas",
        method="PUT",
        body="file",
        headers={"X-Origen": "cuadro-mando"},
    )
    assert upload(destino, datos, "Ventas año.xlsx").startswith("PUT ")
    recibido = servicio.last
    assert recibido.method == "PUT"
    assert recibido.body == b"PK\x03\x04excel"
    assert recibido.headers["Content-Type"] == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert recibido.headers["Content-Disposition"] == (
        "attachment; filename=\"Ventas a?o.xlsx\"; filename*=UTF-8''Ventas%20a%C3%B1o.xlsx"
    )
    assert recibido.headers["X-Origen"] == "cuadro-mando"


def test_autenticaciones(servicio: Receiver, fichero: Path) -> None:
    upload(_destino(servicio.url, auth=RestAuth.BEARER, secret="abc"), fichero, "a.csv")
    assert servicio.last.headers["Authorization"] == "Bearer abc"
    upload(
        _destino(f"{servicio.url}/x", auth=RestAuth.API_KEY, secret="k1", api_key_in="query"),
        fichero,
        "a.csv",
    )
    assert servicio.last.path == "/x?X-API-Key=k1"
    upload(
        _destino(servicio.url, auth=RestAuth.BASIC, username="ana", secret="pw"), fichero, "a.csv"
    )
    assert servicio.last.headers["Authorization"] == "Basic YW5hOnB3"
    oauth = _destino(
        f"{servicio.url}/subir",
        auth=RestAuth.OAUTH2,
        username=CLIENT[0],
        secret=CLIENT[1],
        token_url=f"{servicio.url}/token",
    )
    upload(oauth, fichero, "a.csv")
    assert servicio.tokens == 1
    assert servicio.last.headers["Authorization"] == f"Bearer {TOKEN}"


def test_token_caducado_se_renueva_y_se_repite(servicio: Receiver, fichero: Path) -> None:
    servicio.reply(401, {"error": "expired"})
    oauth = _destino(
        f"{servicio.url}/subir",
        auth=RestAuth.OAUTH2,
        username=CLIENT[0],
        secret=CLIENT[1],
        token_url=f"{servicio.url}/token",
    )
    upload(oauth, fichero, "a.csv")
    assert servicio.tokens == 2
    assert len(servicio.requests) == 2
    assert b"Valencia;3" in servicio.requests[1].body  # el fichero se vuelve a enviar entero


@pytest.mark.parametrize(
    ("status", "retry", "texto"),
    [
        (401, False, "revisa la autenticación"),
        (403, False, "revisa la autenticación"),
        (400, False, "400 Bad Request"),
        (413, False, "413"),
        (429, True, "429"),
        (503, True, "503"),
        (302, False, "pon en el destino la URL final"),
    ],
)
def test_respuestas_de_error(
    servicio: Receiver, fichero: Path, status: int, retry: bool, texto: str
) -> None:
    servicio.reply(status, {"detalle": "motivo"})
    with pytest.raises(RestTargetError, match=texto) as error:
        upload(_destino(servicio.url), fichero, "a.csv")
    assert error.value.retry is retry


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_sin_conexion_se_reintenta(fichero: Path) -> None:
    with pytest.raises(RestTargetError) as error:
        upload(_destino(f"http://127.0.0.1:{_puerto_libre()}/x"), fichero, "a.csv")
    assert error.value.retry


def test_prueba_sin_ruta_no_envia_nada(servicio: Receiver) -> None:
    diag = diagnose(_destino(f"{servicio.url}/subir"))
    estados = {s.key: s.status for s in diag.steps}
    assert estados == {
        "dns": StepStatus.WARNING,  # localhost: aviso de que es el propio contenedor
        "tcp": StepStatus.OK,
        "tls": StepStatus.SKIPPED,
        "request": StepStatus.SKIPPED,
    }
    assert diag.ok
    assert servicio.requests == []


def test_prueba_con_ruta_y_errores(servicio: Receiver) -> None:
    destino = _destino(
        f"{servicio.url}/subir", auth=RestAuth.BEARER, secret="abc", test_path="/salud"
    )
    diag = diagnose(destino)
    assert diag.ok
    assert servicio.last.path == "/salud"
    assert servicio.last.headers["Authorization"] == "Bearer abc"
    servicio.reply(401)
    fallo = diagnose(destino).failure
    assert fallo is not None
    assert (fallo.key, fallo.code) == ("request", "REST-auth")
    servicio.reply(404)
    fallo = diagnose(destino).failure
    assert fallo is not None
    assert fallo.code == "REST-respuesta"
    mal_token = _destino(
        f"{servicio.url}/subir",
        auth=RestAuth.OAUTH2,
        username=CLIENT[0],
        secret="otro",
        token_url=f"{servicio.url}/token",
        test_path="/salud",
    )
    diag = diagnose(mal_token)
    fallo = diag.failure
    assert fallo is not None
    assert (fallo.key, fallo.code) == ("token", "REST-token")
    assert diag.steps[-1].status == StepStatus.SKIPPED


def test_https_con_ca_propia(tmp_path: Path, fichero: Path) -> None:
    cert = create_server_cert(tmp_path, ["localhost"])
    ca = cert.ca_file.read_text(encoding="utf-8")
    with receiver(cert) as servicio:
        sin_ca = diagnose(_destino(f"{servicio.url}/subir"))
        fallo = sin_ca.failure
        assert fallo is not None
        assert fallo.key == "tls"
        destino = _destino(f"{servicio.url}/subir", ca_pem=ca, test_path="/salud")
        diag = diagnose(destino)
        assert diag.ok, diag.failure
        assert upload(destino, fichero, "a.csv").endswith("→ 201")
        with pytest.raises(RestTargetError, match="Añade la CA") as error:
            upload(_destino(f"{servicio.url}/subir"), fichero, "a.csv")
        assert not error.value.retry
