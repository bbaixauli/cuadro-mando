"""Servidores SFTP de los envíos (#100), con ``paramiko``.

Dirección ``sftp://servidor[:puerto]/carpeta``; la carpeta es relativa a la de inicio del
usuario. Autenticación con contraseña o con clave privada
(con frase de paso opcional). Se verifica la **huella del servidor** (``SHA256:…``): *Probar
destino* la muestra, la administración la acepta y se guarda con el destino; si cambia, la entrega
falla. El fichero se escribe como ``nombre.part`` y se renombra al terminar.
"""

from __future__ import annotations

import contextlib
import io
import posixpath
import socket
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import paramiko
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.types import PrivateKeyTypes

from cuadro_mando.diagnostics import Diagnosis, Done, StepFailed
from cuadro_mando.diagnostics.catalog import Kind
from cuadro_mando.diagnostics.network import resolve, tcp

DEFAULT_PORT = 22


class SftpError(Exception):
    """No se ha podido entregar. ``retry``: fallo de red que conviene reintentar."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.retry = retry


class HostKeyError(SftpError):
    """La huella del servidor no es la guardada (o no hay ninguna guardada)."""


def folder_parts(path: str) -> tuple[str, ...]:
    parts = tuple(p for p in unquote(path).split("/") if p)
    for part in parts:
        if part in {".", ".."} or "\\" in part or "\x00" in part:
            raise ValueError(f"Nombre de carpeta no válido en la dirección: «{part}»")
    return parts


@dataclass(frozen=True, slots=True)
class SftpAddress:
    host: str
    port: int = DEFAULT_PORT
    folder: tuple[str, ...] = ()

    @classmethod
    def parse(cls, value: str) -> SftpAddress:
        """``sftp://servidor[:puerto][/carpeta…]``; ``ValueError`` si no vale."""
        parts = urlsplit(value.strip())
        if parts.scheme != "sftp" or not parts.hostname:
            raise ValueError("La dirección debe ser sftp://servidor/carpeta")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("La dirección no lleva usuario, contraseña ni parámetros")
        return cls(parts.hostname, parts.port or DEFAULT_PORT, folder_parts(parts.path))

    def __str__(self) -> str:
        port = "" if self.port == DEFAULT_PORT else f":{self.port}"
        return f"sftp://{self.host}{port}/{'/'.join(self.folder)}"

    def path(self, *parts: str) -> str:
        """Ruta en el servidor: relativa a la carpeta de inicio del usuario."""
        return posixpath.join(*self.folder, *parts) if (self.folder or parts) else "."


def load_key(text: str, passphrase: str | None) -> paramiko.PKey:
    """Clave privada (OpenSSH, PEM o PKCS#8; RSA, ECDSA o Ed25519). ``ValueError`` si no vale.

    Se lee con ``cryptography`` (que admite todos esos formatos y avisa de una frase de paso que
    falta o no es la buena) y se pasa a ``paramiko`` en formato OpenSSH.
    """
    data = text.strip().encode()
    password = passphrase.encode() if passphrase else None
    # Las dos funciones devuelven uniones distintas (la SSH incluye tipos híbridos).
    key: PrivateKeyTypes | Any
    try:
        if b"OPENSSH PRIVATE KEY" in data:
            key = serialization.load_ssh_private_key(data, password)
        else:
            key = serialization.load_pem_private_key(data, password)
    except TypeError as exc:
        if password is None:
            raise ValueError("La clave está cifrada: falta la frase de paso") from exc
        raise ValueError("La clave no está cifrada: deja vacía la frase de paso") from exc
    except ValueError as exc:
        raise ValueError(
            "No es una clave privada válida, o la frase de paso no es la buena"
        ) from exc
    except UnsupportedAlgorithm as exc:
        raise ValueError(f"Tipo de clave no admitido: {exc}") from exc
    openssh = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH,
        serialization.NoEncryption(),
    ).decode()
    for cls in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
        with contextlib.suppress(paramiko.SSHException):
            return cls.from_private_key(io.StringIO(openssh))
    raise ValueError("Tipo de clave no admitido (solo RSA, ECDSA o Ed25519)")


def public_key_line(key: paramiko.PKey) -> str:
    """Línea para ``authorized_keys``."""
    return f"{key.get_name()} {key.get_base64()}"


@dataclass(frozen=True, slots=True)
class SftpTarget:
    address: SftpAddress
    username: str
    password: str | None = None
    private_key: str | None = None
    """Clave privada en texto; con ella, ``password`` es su frase de paso."""
    host_key: str | None = None
    """Huella aceptada del servidor (``SHA256:…``)."""
    timeout: int = 30


def _transport(target: SftpTarget) -> paramiko.Transport:
    try:
        sock = socket.create_connection(
            (target.address.host, target.address.port), timeout=target.timeout
        )
    except OSError as exc:
        raise SftpError(f"No se puede conectar con el servidor SFTP: {exc}", retry=True) from exc
    transport = paramiko.Transport(sock)
    transport.banner_timeout = target.timeout
    transport.auth_timeout = target.timeout
    try:
        transport.start_client(timeout=target.timeout)
    except (paramiko.SSHException, OSError, EOFError) as exc:
        transport.close()
        raise SftpError(f"El servidor no responde como SSH: {exc}", retry=True) from exc
    return transport


def fingerprint(transport: paramiko.Transport) -> tuple[str, str]:
    key = transport.get_remote_server_key()
    return key.fingerprint, key.get_name()


def _authenticate(transport: paramiko.Transport, target: SftpTarget) -> None:
    try:
        if target.private_key:
            key = load_key(target.private_key, target.password)
            transport.auth_publickey(target.username, key)
        else:
            transport.auth_password(target.username, target.password or "")
    except paramiko.AuthenticationException as exc:
        raise SftpError("El servidor SFTP no acepta el usuario, la contraseña o la clave") from exc
    except ValueError as exc:
        raise SftpError(f"Clave privada de la credencial: {exc}") from exc


@contextlib.contextmanager
def _client(target: SftpTarget, *, check_host_key: bool = True) -> Iterator[paramiko.SFTPClient]:
    transport = _transport(target)
    try:
        if check_host_key:
            found, _ = fingerprint(transport)
            if not target.host_key:
                raise HostKeyError(
                    "El destino no tiene huella del servidor guardada (la del servidor es "
                    f"{found}): pruébalo y acéptala en Administración → Conexiones → Destinos"
                )
            if found != target.host_key:
                raise HostKeyError(
                    f"La huella del servidor ha cambiado: es {found} y la guardada es "
                    f"{target.host_key}. Si el cambio es legítimo, acepta la nueva en el destino"
                )
        _authenticate(transport, target)
        client = paramiko.SFTPClient.from_transport(transport)
        if client is None:
            raise SftpError("El servidor no ofrece SFTP")
        with client:
            yield client
    finally:
        transport.close()


def _makedirs(client: paramiko.SFTPClient, parts: Sequence[str]) -> None:
    path = ""
    for part in parts:
        path = posixpath.join(path, part) if path else part
        try:
            client.stat(path)
        except FileNotFoundError:
            client.mkdir(path)


def _replace(client: paramiko.SFTPClient, source: str, target: str) -> None:
    try:
        client.posix_rename(source, target)
    except OSError:
        # Sin la extensión posix-rename de OpenSSH, rename no sustituye: se borra antes.
        with contextlib.suppress(FileNotFoundError):
            client.remove(target)
        client.rename(source, target)


def upload(target: SftpTarget, folder: Sequence[str], local: Path, name: str) -> str:
    """Sube ``local`` como ``name`` en la carpeta del destino más ``folder`` (que se crea) y
    devuelve la dirección del fichero."""
    parts = (*target.address.folder, *folder)
    final = posixpath.join(*parts, name) if parts else name
    try:
        with _client(target) as client:
            _makedirs(client, parts)
            with local.open("rb") as src:
                client.putfo(src, f"{final}.part", confirm=True)
            _replace(client, f"{final}.part", final)
    except SftpError:
        raise
    except (TimeoutError, paramiko.SSHException, EOFError) as exc:
        raise SftpError(f"Se ha cortado la conexión SFTP: {exc}", retry=True) from exc
    except OSError as exc:
        raise SftpError(f"El servidor SFTP no deja escribir {final}: {exc}") from exc
    port = "" if target.address.port == DEFAULT_PORT else f":{target.address.port}"
    return f"sftp://{target.address.host}{port}/{final}"


# --- Diagnóstico ----------------------------------------------------------------------------------


def _host_key(target: SftpTarget) -> Done:
    transport = _transport(target)
    try:
        found, kind = fingerprint(transport)
    finally:
        transport.close()
    detail = {"fingerprint": found, "key_type": kind}
    if not target.host_key:
        return Done(
            f"Huella del servidor ({kind}): {found}.",
            warning="La huella no está guardada: compruébala con la administración del servidor "
            "y acéptala. Sin ella no se entrega nada.",
            detail=detail,
        )
    if found != target.host_key:
        raise StepFailed(
            f"La huella del servidor ha cambiado: es {found} y la guardada es {target.host_key}.",
            "Puede ser un servidor nuevo o reinstalado, o alguien suplantándolo. Compruébalo con "
            "la administración del servidor antes de aceptar la nueva.",
            code="SFTP-huella",
            detail=detail,
        )
    return Done(f"Huella del servidor ({kind}) igual a la guardada: {found}.", detail=detail)


def _login(target: SftpTarget) -> Done:
    try:
        with _client(target, check_host_key=False):
            pass
    except SftpError as exc:
        raise StepFailed(
            str(exc),
            "Revisa el usuario y la contraseña o la clave de la credencial. Con clave, su parte "
            "pública debe estar en ~/.ssh/authorized_keys del usuario en el servidor.",
            code="SFTP-auth",
        ) from exc
    how = "con clave" if target.private_key else "con contraseña"
    return Done(f"Sesión SFTP iniciada como {target.username} ({how}).")


def _write(target: SftpTarget) -> Done:
    name = f".cuadro-mando-prueba-{uuid.uuid4().hex[:8]}.txt"
    where = target.address.path()
    try:
        with _client(target, check_host_key=False) as client:
            try:
                client.stat(where)
            except FileNotFoundError as exc:
                raise StepFailed(
                    f"No existe la carpeta {where} en el servidor.",
                    "La carpeta del destino debe existir (las subcarpetas de cada envío se crean "
                    "solas). Es relativa a la carpeta de inicio del usuario en el servidor.",
                    code="SFTP-carpeta",
                ) from exc
            path = target.address.path(name)
            client.putfo(io.BytesIO(b"Prueba del cuadro de mando\n"), path)
            client.remove(path)
    except OSError as exc:
        raise StepFailed(
            f"No se puede escribir en {where}: {exc}",
            "El usuario necesita permiso para crear, renombrar y borrar ficheros en la carpeta.",
            code="SFTP-escritura",
        ) from exc
    return Done(f"Se ha escrito y borrado un fichero de prueba en {where}.")


def diagnose(target: SftpTarget) -> Diagnosis:
    """DNS, TCP, huella del servidor, inicio de sesión y escritura de un fichero de prueba."""
    diag = Diagnosis(Kind.SFTP)
    host, port = target.address.host, target.address.port
    diag.run("dns", "DNS", lambda: resolve(host, port))
    diag.run("tcp", "Conexión TCP", lambda: tcp(host, port, target.timeout))
    diag.run("host_key", "Huella del servidor", lambda: _host_key(target))
    diag.run("session", "Inicio de sesión", lambda: _login(target))
    diag.run("write", "Escritura en la carpeta", lambda: _write(target))
    return diag
