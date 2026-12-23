"""Pasos de red comunes: DNS, TCP y TLS (con los datos del certificado si falla)."""

from __future__ import annotations

import datetime as dt
import errno
import ipaddress
import socket
import ssl
from collections.abc import Callable
from dataclasses import dataclass

from cryptography import x509
from cryptography.x509.oid import NameOID

from cuadro_mando.diagnostics import Done, StepFailed

CONTAINER_HINT = (
    "La aplicación se ejecuta en un contenedor: «{host}» es el propio contenedor, no el "
    "equipo anfitrión. Para un servicio del anfitrión usa host.docker.internal; para otro "
    "contenedor, su nombre de servicio."
)
EXPIRY_WARNING_DAYS = 30


def is_loopback(host: str) -> bool:
    if host.lower() in {"localhost", "localhost.localdomain"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def resolve(host: str, port: int) -> Done:
    """DNS: direcciones del host (aviso si es la propia máquina)."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise StepFailed(
            f"No se resuelve «{host}»: {exc.strerror or exc}",
            "Revisa el nombre. Desde el contenedor puede no verse el DNS interno (VPN, Docker "
            "Desktop): prueba con la IP.",
            code="DNS",
        ) from exc
    addresses = list(dict.fromkeys(str(info[4][0]) for info in infos))
    return Done(
        f"{host} → {', '.join(addresses[:4])}",
        warning=CONTAINER_HINT.format(host=host) if is_loopback(host) else None,
        detail={"addresses": addresses},
    )


def connect_tcp(host: str, port: int, timeout: float) -> socket.socket:
    """Socket TCP conectado o ``StepFailed`` con la causa (rechazo, tiempo, sin ruta)."""
    try:
        return socket.create_connection((host, port), timeout=timeout)
    except ConnectionRefusedError as exc:
        hint = "Revisa el puerto y que el servicio esté arrancado y escuche en esa interfaz."
        if is_loopback(host):
            hint += " " + CONTAINER_HINT.format(host=host)
        raise StepFailed(
            f"Conexión rechazada en {host}:{port}: no hay nada escuchando en ese puerto.",
            hint,
            code="TCP-rechazada",
        ) from exc
    except TimeoutError as exc:
        raise StepFailed(
            f"Sin respuesta de {host}:{port} en {timeout:g} s.",
            "Suele ser un cortafuegos o la VPN, que no dejan pasar el tráfico desde el "
            "contenedor. Comprueba desde el equipo anfitrión si llega al puerto.",
            code="TCP-tiempo",
        ) from exc
    except OSError as exc:
        if exc.errno in {errno.EHOSTUNREACH, errno.ENETUNREACH}:
            raise StepFailed(
                f"No hay ruta de red hasta {host}:{port} ({exc.strerror}).",
                "Revisa la red, la VPN y que el contenedor tenga acceso a esa red.",
                code="TCP-ruta",
            ) from exc
        raise


def tcp(host: str, port: int, timeout: float) -> Done:
    with connect_tcp(host, port, timeout) as sock:
        peer = sock.getpeername()[0]
    return Done(f"Puerto {port} abierto en {peer}.")


# --- TLS -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CertInfo:
    subject: str
    issuer: str
    names: list[str]
    not_after: dt.datetime
    self_signed: bool

    def summary(self) -> str:
        return (
            f"Certificado de «{self.subject}», emitido por «{self.issuer}», válido hasta "
            f"{self.not_after:%Y-%m-%d}"
        )

    def as_detail(self) -> dict[str, object]:
        return {
            "subject": self.subject,
            "issuer": self.issuer,
            "names": self.names,
            "not_after": self.not_after.isoformat(),
            "self_signed": self.self_signed,
        }


def _name(name: x509.Name) -> str:
    common = name.get_attributes_for_oid(NameOID.COMMON_NAME)
    return str(common[0].value) if common else name.rfc4514_string()


def cert_info(der: bytes) -> CertInfo:
    cert = x509.load_der_x509_certificate(der)
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        names = [str(n) for n in san.get_values_for_type(x509.DNSName)] + [
            str(ip) for ip in san.get_values_for_type(x509.IPAddress)
        ]
    except x509.ExtensionNotFound:
        names = []
    return CertInfo(
        subject=_name(cert.subject),
        issuer=_name(cert.issuer),
        names=names,
        not_after=cert.not_valid_after_utc,
        self_signed=cert.subject == cert.issuer,
    )


def _peer_cert(open_raw: Callable[[], socket.socket], host: str) -> CertInfo | None:
    """Certificado del servidor sin verificarlo (para explicar por qué falla la verificación)."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with context.wrap_socket(open_raw(), server_hostname=host) as tls_sock:
            der = tls_sock.getpeercert(binary_form=True)
    except (OSError, StepFailed):
        return None
    return cert_info(der) if der else None


def _verify_failure(
    exc: ssl.SSLCertVerificationError, cert: CertInfo | None, host: str
) -> StepFailed:
    reason = exc.verify_message or str(exc)
    detail = cert.as_detail() if cert else {}
    seen = f" {cert.summary()}." if cert else ""
    code = exc.verify_code
    if code in {18, 19}:  # autofirmado (el propio o en la cadena)
        return StepFailed(
            f"Certificado autofirmado o de una CA propia: {reason}.{seen}",
            "Añade la CA en PEM en el servidor (campo CA) o en la carpeta /certs. Solo para "
            "pruebas: «TLS sin verificar».",
            code="TLS-autofirmado",
            detail=detail,
        )
    if code == 20:  # noqa: PLR2004 (unable to get local issuer certificate)
        issuer = f"«{cert.issuer}»" if cert else "que lo emite"
        return StepFailed(
            f"No se confía en la CA del certificado: {reason}.{seen}",
            f"Añade en PEM la CA {issuer} en el servidor (campo CA) o en la carpeta /certs.",
            code="TLS-CA",
            detail=detail,
        )
    if code == 10:  # noqa: PLR2004 (certificate has expired)
        return StepFailed(
            f"El certificado ha caducado.{seen}",
            "Hay que renovar el certificado del servidor.",
            code="TLS-caducado",
            detail=detail,
        )
    if code == 62:  # noqa: PLR2004 (hostname mismatch)
        names = ", ".join(cert.names) if cert and cert.names else "otro nombre"
        return StepFailed(
            f"El certificado no es para «{host}»: es para {names}.",
            "Usa en «Host» uno de los nombres del certificado.",
            code="TLS-nombre",
            detail=detail,
        )
    return StepFailed(f"Certificado no válido: {reason}.{seen}", code="TLS", detail=detail)


def tls(
    open_raw: Callable[[], socket.socket], host: str, context: ssl.SSLContext, *, verify: bool
) -> Done:
    """Negociación TLS sobre un socket que ``open_raw`` deja listo para empezarla.

    Si la verificación falla, se vuelve a conectar sin verificar para mostrar el certificado.
    """
    try:
        with context.wrap_socket(open_raw(), server_hostname=host) as tls_sock:
            der = tls_sock.getpeercert(binary_form=True)
            version = tls_sock.version()
    except ssl.SSLCertVerificationError as exc:
        raise _verify_failure(exc, _peer_cert(open_raw, host), host) from exc
    except ssl.SSLError as exc:
        raise StepFailed(
            f"Fallo en la negociación TLS: {exc.reason or exc}.",
            "El servidor no habla TLS en ese puerto, o no admite la versión o los cifrados. "
            "Revisa el puerto y el modo TLS del servidor.",
            code="TLS-protocolo",
        ) from exc
    cert = cert_info(der) if der else None
    message = f"{version}. {cert.summary()}." if cert else f"{version}."
    warning = None
    if cert:
        days = (cert.not_after - dt.datetime.now(dt.UTC)).days
        if days < EXPIRY_WARNING_DAYS:
            warning = f"El certificado caduca en {days} días."
    if not verify:
        warning = (
            "TLS sin verificar: el tráfico va cifrado, pero no se comprueba la identidad del "
            "servidor. Úsalo solo para pruebas."
        )
    return Done(message, warning=warning, detail=cert.as_detail() if cert else {})
