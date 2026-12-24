"""Servicios REST de los envíos (#100), con el cliente de las fuentes REST (#38).

Dirección: la URL a la que se envía (``https://servicio/api/ficheros``), con POST o PUT. El
fichero va en *multipart* (campo ``file`` por defecto) o como cuerpo de la petición, con su tipo
y su nombre en ``Content-Disposition`` (un JSON es el array de filas). La autenticación es la de
las fuentes REST (básica, *bearer*, clave en cabecera o parámetro, OAuth2 *client credentials*),
con el secreto en la credencial del destino. Cuenta como entregado un 2xx; un 408, 429 o 5xx, o
no poder conectar, se reintenta; el resto de respuestas, no.

La prueba no envía datos: DNS, TCP, TLS, el token OAuth2 y, si el destino tiene ruta de prueba,
una petición GET a esa ruta.
"""

from __future__ import annotations

import contextlib
import socket
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urljoin, urlsplit

import httpx2

from cuadro_mando.config import tls_context
from cuadro_mando.connectors.rest import RestAuth, RestError, RestSource, Session
from cuadro_mando.diagnostics import Diagnosis, Done, StepFailed
from cuadro_mando.diagnostics.catalog import Kind
from cuadro_mando.diagnostics.network import connect_tcp, resolve, tcp, tls

MAX_BODY = 300
RETRY_STATUS = frozenset({408, 425, 429})
SERVER_ERROR = 500
UNAUTHORIZED = frozenset({401, 403})

MEDIA_TYPES = {
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".zip": "application/zip",
}

Method = Literal["POST", "PUT"]
BodyMode = Literal["multipart", "file"]


class RestTargetError(Exception):
    """No se ha podido entregar. ``retry``: fallo pasajero (red, 408, 429 o 5xx)."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.retry = retry


@dataclass(frozen=True, slots=True)
class RestAddress:
    url: str
    scheme: str
    host: str
    port: int

    @classmethod
    def parse(cls, value: str) -> RestAddress:
        """``http(s)://servidor[:puerto]/ruta[?parámetros]``; ``ValueError`` si no vale."""
        url = value.strip()
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError("La dirección debe ser una URL http:// o https://")
        if parts.username or parts.password or parts.fragment:
            raise ValueError("La URL no lleva usuario, contraseña ni fragmento (#)")
        try:
            port = parts.port or (443 if parts.scheme == "https" else 80)
        except ValueError as exc:
            raise ValueError("El puerto de la URL no es válido") from exc
        return cls(url, parts.scheme, parts.hostname, port)

    @property
    def origin(self) -> str:
        return f"{self.scheme}://{urlsplit(self.url).netloc}"

    def __str__(self) -> str:
        return self.url


def probe_url(address: RestAddress, path: str | None) -> str | None:
    """URL de la petición de prueba: una ruta desde la raíz del mismo servidor."""
    if not path:
        return None
    if not path.startswith("/") or path.startswith("//"):
        raise ValueError("La ruta de prueba empieza por / (desde la raíz del servidor)")
    return urljoin(address.origin, path)


@dataclass(frozen=True, slots=True)
class RestTarget:
    address: RestAddress
    method: Method = "POST"
    body: BodyMode = "multipart"
    field_name: str = "file"
    auth: RestAuth = RestAuth.NONE
    username: str | None = None
    secret: str | None = None
    api_key_name: str = "X-API-Key"
    api_key_in: Literal["header", "query"] = "header"
    token_url: str | None = None
    scope: str | None = None
    headers: Mapping[str, str] = field(default_factory=dict)
    proxy: str | None = None
    tls_verify: bool = True
    ca_pem: str | None = None
    test_path: str | None = None
    timeout: int = 120

    def __repr__(self) -> str:  # sin el secreto
        return f"RestTarget({self.method} {self.address}, auth={self.auth})"

    def source(self) -> RestSource:
        return RestSource(
            self.address.origin,
            auth=self.auth,
            username=self.username,
            secret=self.secret,
            api_key_name=self.api_key_name,
            api_key_in=self.api_key_in,
            token_url=self.token_url,
            scope=self.scope,
            headers=dict(self.headers),
            proxy=self.proxy,
            tls_verify=self.tls_verify,
            ca_cert=self.ca_pem,
            timeout_seconds=self.timeout,
        )


def media_type(name: str) -> str:
    return MEDIA_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")


def _disposition(name: str) -> str:
    ascii_name = name.encode("ascii", "replace").decode().replace('"', "")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


def _excerpt(response: httpx2.Response) -> str:
    body = response.text.strip().replace("\n", " ")[:MAX_BODY]
    return f" ({body})" if body else ""


def _status_error(response: httpx2.Response) -> RestTargetError:
    code = response.status_code
    reason = f"{code} {response.reason_phrase or ''}".strip()
    if code in UNAUTHORIZED:
        return RestTargetError(
            f"El servicio respondió {reason}: revisa la autenticación y la credencial del "
            f"destino.{_excerpt(response)}"
        )
    if code in RETRY_STATUS or code >= SERVER_ERROR:
        return RestTargetError(f"El servicio respondió {reason}.{_excerpt(response)}", retry=True)
    if code < 400:  # noqa: PLR2004 (3xx: no se siguen redirecciones, llevarían las credenciales)
        where = response.headers.get("location", "")
        return RestTargetError(
            f"El servicio respondió {reason} (redirige a {where or 'otra URL'}): pon en el "
            "destino la URL final."
        )
    return RestTargetError(f"El servicio respondió {reason}.{_excerpt(response)}")


def _transport_error(exc: Exception) -> RestTargetError:
    message = str(exc) or type(exc).__name__
    if "CERTIFICATE_VERIFY_FAILED" in message:
        return RestTargetError(
            f"El certificado del servicio no es válido: {message}. Añade la CA del servicio "
            "al destino."
        )
    return RestTargetError(message, retry=True)


def upload(target: RestTarget, local: Path, name: str) -> str:
    """Envía ``local`` como ``name`` y devuelve la petición y la respuesta (``POST url → 201``)."""
    kind = media_type(name)
    with contextlib.ExitStack() as files:

        def send() -> dict[str, Any]:
            # Un fichero abierto por intento (el token OAuth2 caducado se renueva y se repite).
            handle = files.enter_context(local.open("rb"))
            if target.body == "multipart":
                return {"files": {target.field_name: (name, handle, kind)}}
            return {"content": handle}

        headers = (
            {}
            if target.body == "multipart"
            else {"Content-Type": kind, "Content-Disposition": _disposition(name)}
        )
        try:
            with Session(target.source()) as session:
                response = session.request(
                    target.method, target.address.url, headers=headers, send=send, check=False
                )
        except (RestError, httpx2.HTTPError, OSError) as exc:
            raise _transport_error(exc) from exc
    if not response.is_success:
        raise _status_error(response)
    return f"{target.method} {target.address.url} → {response.status_code}"


# --- Diagnóstico ---------------------------------------------------------------------------------


def _token(session: Session) -> Done:
    try:
        session.token()
    except RestError as exc:
        raise StepFailed(
            str(exc),
            "Revisa la URL del token, el client_id (usuario de la credencial), el secreto y el "
            "ámbito.",
            code="REST-token",
        ) from exc
    return Done("Token obtenido")


def _request(session: Session, url: str) -> Done:
    try:
        response = session.request("GET", url, check=False)
    except RestError as exc:
        raise StepFailed(str(exc), code="REST-respuesta") from exc
    version = f"{response.status_code} {response.reason_phrase or ''}".strip()
    if response.status_code in UNAUTHORIZED:
        raise StepFailed(
            f"El servicio respondió {version}.",
            "Revisa la autenticación y la credencial del destino.",
            code="REST-auth",
        )
    if not response.is_success:
        raise StepFailed(
            f"El servicio respondió {version}.{_excerpt(response)}",
            "Revisa la ruta de prueba: debe responder 2xx a un GET con la autenticación del "
            "destino.",
            code="REST-respuesta",
        )
    return Done(f"El servicio responde ({version})")


def diagnose(target: RestTarget) -> Diagnosis:
    """DNS, TCP y TLS (salvo por proxy), token OAuth2 y petición de prueba (si la hay)."""
    diag = Diagnosis(Kind.REST)
    address = target.address
    if target.proxy:
        message = f"Por el proxy {urlsplit(target.proxy).hostname}: se prueba con la petición."
        for key, title in (("dns", "DNS"), ("tcp", "Conexión TCP"), ("tls", "TLS")):
            diag.skip(key, title, message)
    else:
        diag.run("dns", "DNS", lambda: resolve(address.host, address.port))
        diag.run("tcp", "Conexión TCP", lambda: tcp(address.host, address.port, target.timeout))
        if address.scheme == "https":
            context = tls_context(None, target.ca_pem, verify=target.tls_verify)

            def opener() -> socket.socket:
                return connect_tcp(address.host, address.port, target.timeout)

            diag.run(
                "tls", "TLS", lambda: tls(opener, address.host, context, verify=target.tls_verify)
            )
        else:
            diag.skip("tls", "TLS", "Sin cifrar (http://): la credencial y los datos van en claro.")
    with Session(target.source()) as session:
        if target.auth == RestAuth.OAUTH2:
            diag.run("token", "Token OAuth2", lambda: _token(session))
        url = probe_url(address, target.test_path)
        if url is None:
            diag.skip(
                "request",
                "Petición de prueba",
                "Sin ruta de prueba: no se envía nada hasta la primera entrega.",
            )
        else:
            diag.run("request", "Petición de prueba", lambda: _request(session, url))
    return diag
