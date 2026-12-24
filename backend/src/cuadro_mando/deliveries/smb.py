"""Carpetas de red (SMB 2/3) de los envíos (#100), con ``smbprotocol`` (Python puro).

Dirección ``\\\\servidor\\recurso`` o ``\\\\servidor\\recurso\\carpeta``, con usuario y contraseña
(NTLM). Sin Kerberos ni carpetas montadas. El fichero se escribe como ``nombre.part`` y se renombra
al terminar, para que quien lo recoge no lea uno a medias.
"""

from __future__ import annotations

import contextlib
import re
import shutil
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import smbclient
from smbprotocol.exceptions import LogonFailure, SMBAuthenticationError, SMBException, SMBOSError

from cuadro_mando.diagnostics import Diagnosis, Done, StepFailed
from cuadro_mando.diagnostics.catalog import Kind
from cuadro_mando.diagnostics.network import resolve, tcp

DEFAULT_PORT = 445
_ADDRESS = re.compile(r"^[\\/]{2}([^\\/\s]+)[\\/]+([^\\/]+)((?:[\\/]+[^\\/]+)*)[\\/]*$")
_BAD_PART = re.compile(r'[<>:"|?*\x00-\x1f]')


class SmbError(Exception):
    """No se ha podido escribir en la carpeta. ``retry``: fallo de red que conviene reintentar."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.retry = retry


@dataclass(frozen=True, slots=True)
class SmbAddress:
    server: str
    share: str
    folder: tuple[str, ...] = ()

    @classmethod
    def parse(cls, value: str) -> SmbAddress:
        """``\\\\servidor\\recurso[\\carpeta…]`` (también con ``/``); ``ValueError`` si no vale."""
        match = _ADDRESS.match(value.strip())
        if not match:
            raise ValueError(
                "La dirección debe ser \\\\servidor\\recurso o \\\\servidor\\recurso\\carpeta"
            )
        server, share, rest = match.groups()
        folder = tuple(p for p in re.split(r"[\\/]+", rest) if p)
        for part in (share, *folder):
            if part in {".", ".."} or _BAD_PART.search(part):
                raise ValueError(f"Nombre de carpeta no válido en la dirección: «{part}»")
        return cls(server, share, folder)

    def __str__(self) -> str:
        return "\\".join(("", "", self.server, self.share, *self.folder))

    def path(self, *parts: str) -> str:
        return "\\".join((str(self), *parts))


@dataclass(frozen=True, slots=True)
class SmbTarget:
    address: SmbAddress
    username: str
    password: str
    port: int = DEFAULT_PORT
    encrypt: bool = False
    """Exigir cifrado SMB 3."""
    timeout: int = 30


@contextlib.contextmanager
def _session(target: SmbTarget) -> Iterator[dict[str, Any]]:
    """Sesión propia (sin la caché global de ``smbclient``), cerrada al salir."""
    cache: dict[str, Any] = {}
    try:
        smbclient.register_session(
            target.address.server,
            username=target.username,
            password=target.password,
            port=target.port,
            encrypt=target.encrypt,
            connection_timeout=target.timeout,
            connection_cache=cache,
        )
        yield {"port": target.port, "connection_cache": cache}
    finally:
        with contextlib.suppress(Exception):
            smbclient.reset_connection_cache(connection_cache=cache)


def _error(exc: Exception) -> SmbError:
    if isinstance(exc, LogonFailure | SMBAuthenticationError):
        return SmbError("La carpeta de red no acepta el usuario o la contraseña")
    if isinstance(exc, SMBOSError):
        return SmbError(f"Carpeta de red: {exc.strerror or exc}")
    if isinstance(exc, SMBException):
        return SmbError(f"Carpeta de red: {exc}")
    # smbprotocol lanza ValueError («Failed to connect…») si no llega al servidor.
    return SmbError(f"No se puede conectar con la carpeta de red: {exc}", retry=True)


def upload(target: SmbTarget, folder: Sequence[str], local: Path, name: str) -> str:
    """Sube ``local`` como ``name`` en la carpeta del destino más ``folder`` (que se crea si no
    existe) y devuelve la ruta UNC del fichero."""
    final = target.address.path(*folder, name)
    partial = f"{final}.part"
    try:
        with _session(target) as kw:
            if folder or target.address.folder:
                smbclient.makedirs(target.address.path(*folder), exist_ok=True, **kw)
            with local.open("rb") as src, smbclient.open_file(partial, mode="wb", **kw) as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            smbclient.replace(partial, final, **kw)
    except (SMBException, ValueError, OSError) as exc:
        raise _error(exc) from exc
    return final


# --- Diagnóstico ----------------------------------------------------------------------------------


def _login(target: SmbTarget) -> Done:
    try:
        with _session(target):
            pass
    except (LogonFailure, SMBAuthenticationError) as exc:
        raise StepFailed(
            "El servidor no acepta el usuario o la contraseña.",
            "Revisa la credencial. Si el usuario es de un dominio, escríbelo como DOMINIO\\usuario "
            "o usuario@dominio.",
            code="SMB-auth",
        ) from exc
    except SMBException as exc:
        if target.encrypt and "encrypt" in str(exc).lower():
            raise StepFailed(
                f"El servidor no admite el cifrado SMB 3: {exc}",
                "Desactiva «Exigir cifrado» o activa el cifrado en el servidor.",
                code="SMB-cifrado",
            ) from exc
        raise
    how = "con cifrado SMB 3" if target.encrypt else "sin exigir cifrado"
    return Done(f"Sesión iniciada como {target.username} ({how}).")


def _write(target: SmbTarget) -> Done:
    name = f".cuadro-mando-prueba-{uuid.uuid4().hex[:8]}.txt"
    try:
        with _session(target) as kw:
            root = str(target.address)
            try:
                smbclient.stat(root, **kw)
            except SMBOSError as exc:
                raise StepFailed(
                    f"No existe el recurso o la carpeta {root}: {exc.strerror}",
                    "Revisa el nombre del recurso compartido y de la carpeta. La carpeta del "
                    "destino debe existir (las subcarpetas de cada envío se crean solas).",
                    code="SMB-recurso",
                ) from exc
            path = target.address.path(name)
            with smbclient.open_file(path, mode="wb", **kw) as f:
                f.write(b"Prueba del cuadro de mando\n")
            smbclient.remove(path, **kw)
    except SMBOSError as exc:
        raise StepFailed(
            f"No se puede escribir en {target.address}: {exc.strerror}",
            "El usuario necesita permiso para crear, renombrar y borrar ficheros en la carpeta.",
            code="SMB-escritura",
        ) from exc
    return Done(f"Se ha escrito y borrado un fichero de prueba en {target.address}.")


def diagnose(target: SmbTarget) -> Diagnosis:
    """DNS, TCP, inicio de sesión y escritura de un fichero de prueba (que se borra)."""
    diag = Diagnosis(Kind.SMB)
    server, port = target.address.server, target.port
    diag.run("dns", "DNS", lambda: resolve(server, port))
    diag.run("tcp", "Conexión TCP", lambda: tcp(server, port, target.timeout))
    diag.run("session", "Inicio de sesión", lambda: _login(target))
    diag.run("write", "Escritura en la carpeta", lambda: _write(target))
    return diag
