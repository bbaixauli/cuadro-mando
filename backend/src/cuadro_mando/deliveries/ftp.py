"""Servidores FTP y FTPS de los envíos (#100), con ``ftplib`` (estándar).

Dirección ``ftp://servidor[:puerto]/carpeta``. Por defecto con **TLS explícito** (``AUTH TLS``,
FTPS) verificando el certificado; sin cifrar, la contraseña y los datos viajan en claro, así que
se avisa en la prueba. Modo pasivo por defecto. El fichero se escribe como ``nombre.part`` y se
renombra al terminar.
"""

from __future__ import annotations

import contextlib
import ftplib
import io
import socket
import ssl
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from cuadro_mando.config import tls_context
from cuadro_mando.deliveries.sftp import folder_parts
from cuadro_mando.diagnostics import Diagnosis, Done, StepFailed
from cuadro_mando.diagnostics.catalog import Kind
from cuadro_mando.diagnostics.network import connect_tcp, resolve, tcp, tls

DEFAULT_PORT = 21
_LOGIN_FAILED = "530"


class FtpError(Exception):
    """No se ha podido entregar. ``retry``: fallo pasajero (red o respuesta 4xx)."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.retry = retry


@dataclass(frozen=True, slots=True)
class FtpAddress:
    host: str
    port: int = DEFAULT_PORT
    folder: tuple[str, ...] = ()

    @classmethod
    def parse(cls, value: str) -> FtpAddress:
        """``ftp://servidor[:puerto][/carpeta…]``; ``ValueError`` si no vale."""
        parts = urlsplit(value.strip())
        if parts.scheme != "ftp" or not parts.hostname:
            raise ValueError("La dirección debe ser ftp://servidor/carpeta")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("La dirección no lleva usuario, contraseña ni parámetros")
        return cls(parts.hostname, parts.port or DEFAULT_PORT, folder_parts(parts.path))

    def __str__(self) -> str:
        port = "" if self.port == DEFAULT_PORT else f":{self.port}"
        return f"ftp://{self.host}{port}/{'/'.join(self.folder)}"


@dataclass(frozen=True, slots=True)
class FtpTarget:
    address: FtpAddress
    username: str
    password: str
    tls: bool = True
    """TLS explícito (``AUTH TLS``)."""
    tls_verify: bool = True
    ca_pem: str | None = None
    passive: bool = True
    timeout: int = 30

    def context(self) -> ssl.SSLContext:
        return tls_context(None, self.ca_pem, verify=self.tls_verify)


@contextlib.contextmanager
def _session(target: FtpTarget) -> Iterator[ftplib.FTP]:
    # Sin TLS solo si el destino lo pide (redes internas): la prueba lo avisa.
    ftp = ftplib.FTP_TLS(context=target.context()) if target.tls else ftplib.FTP()  # noqa: S321
    try:
        ftp.connect(target.address.host, target.address.port, timeout=target.timeout)
        if isinstance(ftp, ftplib.FTP_TLS):
            ftp.auth()
            ftp.login(target.username, target.password)
            ftp.prot_p()
        else:
            ftp.login(target.username, target.password)
        ftp.set_pasv(target.passive)
        yield ftp
    finally:
        with contextlib.suppress(Exception):
            ftp.quit()
        ftp.close()


def _error(exc: Exception, what: str) -> FtpError:
    if isinstance(exc, ftplib.error_perm):
        if str(exc).startswith(_LOGIN_FAILED):
            return FtpError("El servidor FTP no acepta el usuario o la contraseña")
        return FtpError(f"{what}: {exc}")
    if isinstance(exc, ftplib.error_temp):
        return FtpError(f"{what}: {exc}", retry=True)
    if isinstance(exc, ssl.SSLCertVerificationError):
        return FtpError(f"El certificado del servidor FTP no es válido: {exc.verify_message}")
    return FtpError(f"No se puede conectar con el servidor FTP: {exc}", retry=True)


def _cd(ftp: ftplib.FTP, parts: Sequence[str], *, create: bool) -> None:
    for part in parts:
        try:
            ftp.cwd(part)
        except ftplib.error_perm:
            if not create:
                raise
            ftp.mkd(part)
            ftp.cwd(part)


def _replace(ftp: ftplib.FTP, source: str, target: str) -> None:
    try:
        ftp.rename(source, target)
    except ftplib.error_perm:
        # Muchos servidores no sustituyen al renombrar: se borra el anterior y se repite.
        with contextlib.suppress(ftplib.error_perm):
            ftp.delete(target)
        ftp.rename(source, target)


def upload(target: FtpTarget, folder: Sequence[str], local: Path, name: str) -> str:
    """Sube ``local`` como ``name`` en la carpeta del destino más ``folder`` (que se crea) y
    devuelve la dirección del fichero."""
    try:
        with _session(target) as ftp:
            _cd(ftp, target.address.folder, create=False)
            _cd(ftp, folder, create=True)
            with local.open("rb") as src:
                ftp.storbinary(f"STOR {name}.part", src)
            _replace(ftp, f"{name}.part", name)
    except (ftplib.Error, OSError, EOFError) as exc:
        raise _error(exc, "El servidor FTP no deja escribir el fichero") from exc
    path = "/".join((*target.address.folder, *folder, name))
    port = "" if target.address.port == DEFAULT_PORT else f":{target.address.port}"
    return f"ftp://{target.address.host}{port}/{path}"


# --- Diagnóstico ----------------------------------------------------------------------------------


def _auth_tls_socket(target: FtpTarget) -> socket.socket:
    """Socket con ``AUTH TLS`` aceptado, listo para la negociación TLS."""
    sock = connect_tcp(target.address.host, target.address.port, target.timeout)
    stream = sock.makefile("rb")

    def reply() -> str:
        line = stream.readline().decode(errors="replace")
        while line[3:4] == "-":  # respuesta de varias líneas
            line = stream.readline().decode(errors="replace")
        if not line:
            raise StepFailed("El servidor ha cerrado la conexión.", code="PROTOCOLO")
        return line.strip()

    greeting = reply()
    if not greeting.startswith("220"):
        sock.close()
        raise StepFailed(f"El servidor no saluda como FTP: {greeting}", code="PROTOCOLO")
    sock.sendall(b"AUTH TLS\r\n")
    answer = reply()
    if not answer.startswith("234"):
        sock.close()
        raise StepFailed(
            f"El servidor no admite TLS explícito (AUTH TLS): {answer}",
            "Activa FTPS en el servidor o, solo en una red interna, desactiva TLS en el destino.",
            code="FTP-tls",
        )
    return sock


def _login(target: FtpTarget) -> Done:
    try:
        with _session(target) as ftp:
            welcome = (ftp.welcome or "").splitlines()[0] if ftp.welcome else ""
    except ftplib.error_perm as exc:
        if str(exc).startswith(_LOGIN_FAILED):
            raise StepFailed(
                f"El servidor no acepta el usuario o la contraseña: {exc}",
                "Revisa la credencial del destino.",
                code="FTP-auth",
            ) from exc
        raise
    warning = None
    if not target.tls:
        warning = (
            "Sin cifrar: la contraseña y los datos viajan en claro. Úsalo solo en redes internas."
        )
    mode = "pasivo" if target.passive else "activo"
    return Done(f"Sesión iniciada como {target.username} (modo {mode}). {welcome}", warning=warning)


def _write(target: FtpTarget) -> Done:
    name = f".cuadro-mando-prueba-{uuid.uuid4().hex[:8]}.txt"
    where = "/" + "/".join(target.address.folder)
    with _session(target) as ftp:
        try:
            _cd(ftp, target.address.folder, create=False)
        except ftplib.error_perm as exc:
            raise StepFailed(
                f"No existe la carpeta {where}: {exc}",
                "La carpeta del destino debe existir (las subcarpetas de cada envío se crean "
                "solas). Es relativa a la carpeta de inicio del usuario.",
                code="FTP-carpeta",
            ) from exc
        try:
            ftp.storbinary(f"STOR {name}", io.BytesIO(b"Prueba del cuadro de mando\n"))
            ftp.delete(name)
        except ftplib.error_perm as exc:
            raise StepFailed(
                f"No se puede escribir en {where}: {exc}",
                "El usuario necesita permiso para crear, renombrar y borrar ficheros en la "
                "carpeta.",
                code="FTP-escritura",
            ) from exc
        except (OSError, EOFError) as exc:
            raise StepFailed(
                f"Falla la transferencia de datos: {exc}",
                "Con modo pasivo, el cortafuegos debe dejar pasar los puertos de datos que anuncia "
                "el servidor; prueba el modo activo si el servidor está en la misma red.",
                code="FTP-datos",
            ) from exc
    return Done(f"Se ha escrito y borrado un fichero de prueba en {where}.")


def diagnose(target: FtpTarget) -> Diagnosis:
    """DNS, TCP, TLS (``AUTH TLS``), inicio de sesión y escritura de un fichero de prueba."""
    diag = Diagnosis(Kind.FTP)
    host, port = target.address.host, target.address.port
    diag.run("dns", "DNS", lambda: resolve(host, port))
    diag.run("tcp", "Conexión TCP", lambda: tcp(host, port, target.timeout))
    if target.tls:
        opener: Callable[[], socket.socket] = lambda: _auth_tls_socket(target)  # noqa: E731
        diag.run(
            "tls", "TLS", lambda: tls(opener, host, target.context(), verify=target.tls_verify)
        )
    else:
        diag.skip("tls", "TLS", "Sin cifrar (TLS desactivado en el destino).")
    diag.run("session", "Inicio de sesión", lambda: _login(target))
    diag.run("write", "Escritura en la carpeta", lambda: _write(target))
    return diag
