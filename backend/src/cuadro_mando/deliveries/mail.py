"""Correo de los envíos (#100): conexión SMTP, mensajes y diagnóstico por pasos.

Un solo servidor para toda la aplicación (``CM_MAIL__*`` o *Administración → Configuración*).
"""

from __future__ import annotations

import contextlib
import re
import smtplib
import socket
import ssl
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from cuadro_mando.config import MailSecurity, MailSettings, tls_context
from cuadro_mando.diagnostics import Diagnosis, Done, StepFailed
from cuadro_mando.diagnostics.catalog import Kind
from cuadro_mando.diagnostics.network import connect_tcp, resolve, tcp, tls

ADDRESS = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+")
MAX_RECIPIENTS = 50


class MailError(Exception):
    """No se ha podido enviar el correo (configuración, servidor o direcciones).

    ``retry``: es un fallo pasajero (red, servidor ocupado, código 4xx) que conviene reintentar.
    """

    def __init__(self, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.retry = retry


@dataclass(frozen=True, slots=True)
class Attachment:
    name: str
    content: bytes
    media_type: str
    """Tipo MIME, p. ej. ``text/csv``."""


def check_addresses(settings: MailSettings, addresses: Iterable[str]) -> list[str]:
    """Problemas de una lista de direcciones (formato y dominios permitidos)."""
    problems = []
    for address in addresses:
        if not ADDRESS.fullmatch(address):
            problems.append(f"Dirección no válida: {address}")
        elif not settings.allows(address):
            problems.append(
                f"{address}: solo se puede enviar a {', '.join(settings.allowed_domains)}"
            )
    return problems


def _context(settings: MailSettings) -> ssl.SSLContext:
    return tls_context(None, settings.ca_pem, verify=settings.tls_verify)


@contextlib.contextmanager
def smtp(settings: MailSettings) -> Iterator[smtplib.SMTP]:
    """Conexión al servidor, ya en TLS (según la seguridad) y con la sesión iniciada."""
    if not settings.host:
        raise MailError("Falta el servidor de correo (CM_MAIL__HOST)")
    timeout = settings.timeout_seconds
    client: smtplib.SMTP
    if settings.security == MailSecurity.TLS:
        client = smtplib.SMTP_SSL(
            settings.host, settings.port, timeout=timeout, context=_context(settings)
        )
    else:
        client = smtplib.SMTP(settings.host, settings.port, timeout=timeout)
    try:
        client.ehlo()
        if settings.security == MailSecurity.STARTTLS:
            client.starttls(context=_context(settings))
            client.ehlo()
        if settings.username:
            password = settings.password.get_secret_value() if settings.password else ""
            client.login(settings.username, password)
        yield client
    finally:
        with contextlib.suppress(smtplib.SMTPException, OSError):
            client.quit()


def build_message(
    settings: MailSettings,
    *,
    to: list[str],
    cc: list[str] | None = None,
    subject: str,
    body: str,
    attachment: Attachment | None = None,
) -> EmailMessage:
    if not settings.from_address:
        raise MailError("Falta el remitente (CM_MAIL__FROM_ADDRESS)")
    message = EmailMessage()
    message["From"] = formataddr((settings.from_name, settings.from_address))
    if to:
        message["To"] = ", ".join(to)
    if cc:
        message["Cc"] = ", ".join(cc)
    message["Subject"] = re.sub(r"[\r\n]+", " ", subject)
    message["Message-ID"] = make_msgid(domain=settings.from_address.rsplit("@", 1)[-1])
    message.set_content(body)
    if attachment is not None:
        maintype, _, subtype = attachment.media_type.partition("/")
        message.add_attachment(
            attachment.content,
            maintype=maintype,
            subtype=subtype.split(";")[0].strip() or "octet-stream",
            filename=attachment.name,
        )
    return message


def send(settings: MailSettings, message: EmailMessage, recipients: list[str]) -> None:
    """Envía ``message`` a ``recipients`` (para, copia y copia oculta)."""
    if not settings.enabled:
        raise MailError("El correo está desactivado (Administración → Configuración → Correo)")
    if not recipients:
        raise MailError("El envío no tiene direcciones")
    problems = check_addresses(settings, recipients)
    if problems:
        raise MailError("; ".join(problems))
    try:
        with smtp(settings) as client:
            refused = client.send_message(message, to_addrs=recipients)
    except smtplib.SMTPRecipientsRefused as exc:
        raise MailError(f"El servidor rechaza las direcciones: {_refused(exc.recipients)}") from exc
    except smtplib.SMTPAuthenticationError as exc:
        raise MailError(f"El servidor no acepta el usuario o la contraseña: {_reply(exc)}") from exc
    except smtplib.SMTPResponseException as exc:
        raise MailError(
            f"El servidor de correo responde {exc.smtp_code}: {_reply(exc)}",
            retry=400 <= exc.smtp_code < 500,  # noqa: PLR2004 (4xx: fallo temporal en SMTP)
        ) from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise MailError(f"No se puede enviar el correo: {exc}", retry=True) from exc
    if refused:
        raise MailError(f"El servidor rechaza algunas direcciones: {_refused(refused)}")


def _reply(exc: smtplib.SMTPResponseException) -> str:
    error = exc.smtp_error
    return error.decode(errors="replace") if isinstance(error, bytes) else str(error)


def _refused(recipients: dict[str, tuple[int, bytes]]) -> str:
    return ", ".join(
        f"{address} ({code} {reply.decode(errors='replace')})"
        for address, (code, reply) in recipients.items()
    )


# --- Diagnóstico ----------------------------------------------------------------------------------


def _config(settings: MailSettings, to: str | None) -> Done:
    if not settings.host:
        raise StepFailed("Falta el servidor SMTP.", code="CORREO-config")
    if not settings.from_address:
        raise StepFailed("Falta el remitente.", code="CORREO-config")
    if to is not None:
        problems = check_addresses(settings, [to])
        if problems:
            raise StepFailed(
                problems[0],
                "La dirección de prueba también debe estar en un dominio permitido.",
                code="CORREO-dominio",
            )
    warning = None
    if not settings.enabled:
        warning = "El correo está desactivado: la prueba funciona, pero no se enviará nada."
    elif settings.security == MailSecurity.NONE:
        warning = (
            "Sin cifrar: la contraseña y los datos viajan en claro. Úsalo solo en redes internas."
        )
    elif not settings.public_url:
        warning = (
            "Sin URL pública, los ficheros que superen el tamaño máximo de los adjuntos no se "
            "podrán enviar."
        )
    return Done(
        f"{settings.host}:{settings.port} ({settings.security.value}), remitente "
        f"{settings.from_address}.",
        warning=warning,
    )


def _starttls_socket(settings: MailSettings) -> socket.socket:
    """Socket ya con ``STARTTLS`` aceptado, listo para la negociación TLS."""
    assert settings.host is not None  # noqa: S101
    sock = connect_tcp(settings.host, settings.port, settings.timeout_seconds)
    stream = sock.makefile("rb")

    def reply() -> tuple[int, str]:
        lines = []
        while True:
            line = stream.readline().decode(errors="replace")
            if not line:
                raise StepFailed("El servidor ha cerrado la conexión.", code="PROTOCOLO")
            lines.append(line[4:].strip())
            if line[3:4] != "-":
                return int(line[:3]), " ".join(lines)

    def expect_220(failure: Callable[[int, str], StepFailed]) -> None:
        code, text = reply()
        if code != 220:  # noqa: PLR2004
            raise failure(code, text)

    try:
        expect_220(
            lambda code, text: StepFailed(
                f"El servidor no saluda como SMTP: {code} {text}", code="PROTOCOLO"
            )
        )
        sock.sendall(b"EHLO cuadro-mando\r\n")
        reply()
        sock.sendall(b"STARTTLS\r\n")
        expect_220(
            lambda code, text: StepFailed(
                f"El servidor no acepta STARTTLS: {code} {text}",
                "Prueba con la seguridad «tls» (puerto 465) o «none» si es un servidor interno.",
                code="CORREO-starttls",
            )
        )
    except BaseException:
        stream.close()
        sock.close()
        raise
    stream.close()
    return sock


def _session(settings: MailSettings) -> Done:
    try:
        with smtp(settings) as client:
            features = sorted(client.esmtp_features)
    except smtplib.SMTPAuthenticationError as exc:
        raise StepFailed(
            f"El servidor no acepta el usuario o la contraseña: {exc.smtp_code} {_reply(exc)}",
            "Revisa el usuario y la contraseña. En Microsoft 365 o Gmail puede hacer falta una "
            "contraseña de aplicación.",
            code="CORREO-auth",
        ) from exc
    except smtplib.SMTPNotSupportedError as exc:
        raise StepFailed(
            "El servidor no admite iniciar sesión (AUTH) en esta conexión.",
            "Algunos servidores solo lo permiten con TLS: revisa la seguridad. Si no hace falta "
            "usuario, déjalo vacío.",
            code="CORREO-auth",
        ) from exc
    who = f"como {settings.username}" if settings.username else "sin usuario"
    return Done(f"Sesión iniciada {who}.", detail={"features": features})


def _send_test(settings: MailSettings, to: str) -> Done:
    message = build_message(
        settings,
        to=[to],
        subject="Prueba del correo del cuadro de mando",
        body=(
            "Este es un correo de prueba de Administración → Configuración → Correo.\n\n"
            "Si lo recibes, los envíos de las consultas planificadas pueden usar este servidor."
        ),
    )
    try:
        with smtp(settings) as client:
            refused = client.send_message(message, to_addrs=[to])
    except smtplib.SMTPRecipientsRefused as exc:
        raise StepFailed(
            f"El servidor rechaza la dirección: {_refused(exc.recipients)}",
            "El servidor puede no permitir el reenvío (relay) a otros dominios con este usuario.",
            code="CORREO-destinatario",
        ) from exc
    except smtplib.SMTPSenderRefused as exc:
        raise StepFailed(
            f"El servidor rechaza el remitente {settings.from_address}: {_reply(exc)}",
            "El usuario debe poder enviar en nombre del remitente.",
            code="CORREO-remitente",
        ) from exc
    if refused:
        raise StepFailed(f"Dirección rechazada: {_refused(refused)}", code="CORREO-destinatario")
    return Done(f"Correo de prueba enviado a {to}.")


def diagnose_mail(settings: MailSettings, to: str | None = None) -> Diagnosis:
    """Configuración, DNS, TCP, TLS, sesión y, con ``to``, un correo de prueba."""
    diag = Diagnosis(Kind.MAIL)
    diag.run("config", "Configuración", lambda: _config(settings, to))
    host = settings.host or ""
    timeout = settings.timeout_seconds
    diag.run("dns", "DNS", lambda: resolve(host, settings.port))
    diag.run("tcp", "Conexión TCP", lambda: tcp(host, settings.port, timeout))
    verify = settings.tls_verify
    if settings.security == MailSecurity.TLS:
        diag.run(
            "tls",
            "TLS",
            lambda: tls(
                lambda: connect_tcp(host, settings.port, timeout),
                host,
                _context(settings),
                verify=verify,
            ),
        )
    elif settings.security == MailSecurity.STARTTLS:
        diag.run(
            "tls",
            "STARTTLS",
            lambda: tls(
                lambda: _starttls_socket(settings), host, _context(settings), verify=verify
            ),
        )
    else:
        diag.skip("tls", "TLS", "Sin cifrar (seguridad «none»).")
    diag.run("session", "Inicio de sesión SMTP", lambda: _session(settings))
    if to is None:
        diag.skip("send", "Correo de prueba", "Sin dirección de prueba.")
    else:
        diag.run("send", "Correo de prueba", lambda: _send_test(settings, to))
    return diag
