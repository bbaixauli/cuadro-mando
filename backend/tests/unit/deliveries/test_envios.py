"""Envíos (#100): plantillas, opciones, direcciones, correo y enlaces públicos."""

from __future__ import annotations

import datetime as dt
import ssl
from pathlib import Path

import pyarrow.fs as pafs
import pytest
from pydantic import ValidationError

from cuadro_mando.config import MailSettings
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import DeliveryRun
from cuadro_mando.deliveries import links
from cuadro_mando.deliveries.mail import (
    Attachment,
    MailError,
    build_message,
    check_addresses,
    diagnose_mail,
    send,
)
from cuadro_mando.deliveries.options import EmailOptions
from cuadro_mando.deliveries.templates import Mode, TemplateContext, TemplateError, check, render
from cuadro_mando.diagnostics import StepStatus
from tests.support.smtp import FakeSmtp
from tests.support.tls import create_server_cert

CTX = TemplateContext(
    query="Ventas / provincia",
    when=dt.datetime(2026, 12, 24, 9, 5, tzinfo=dt.UTC),
    rows=1234,
    params={"provincia": "València", "años": [2025, 2026], "ruta": "../../etc"},
)


# --- Plantillas ---------------------------------------------------------------------------------


def test_variables_y_formato_de_fecha() -> None:
    assert render("ventas-{param.provincia}-{fecha:%Y%m%d}", CTX, Mode.FILE) == (
        "ventas-València-20261224"
    )
    assert render("{fecha}", CTX, Mode.FILE) == "20261224-0905"
    assert render("{consulta} del {fecha}: {filas} filas", CTX, Mode.TEXT) == (
        "Ventas / provincia del 24/12/2026 09:05: 1234 filas"
    )
    assert render("{param.años}", CTX, Mode.TEXT) == "2025-2026"
    assert render("{{literal}} {filas}", CTX, Mode.TEXT) == "{literal} 1234"


def test_los_nombres_de_fichero_no_cambian_de_carpeta() -> None:
    assert render("{consulta}", CTX, Mode.FILE) == "Ventas - provincia"
    assert render("{param.ruta}", CTX, Mode.FILE) == "-.-etc"
    assert "/" not in render("a/{param.ruta}/b", CTX, Mode.FILE)
    assert render(".oculto", CTX, Mode.FILE) == "oculto"
    with pytest.raises(TemplateError, match="vacío"):
        render("..", CTX, Mode.FILE)


def test_el_asunto_no_puede_anadir_cabeceras() -> None:
    ctx = TemplateContext("Ventas\r\nBcc: espia@fuera.com", CTX.when)
    assert render("{consulta}", ctx, Mode.SUBJECT) == "Ventas Bcc: espia@fuera.com"


@pytest.mark.parametrize(
    ("template", "error"),
    [
        ("{desconocida}", "Variable desconocida"),
        ("{param.otro}", "no tiene el parámetro «otro»"),
        ("{fecha:}", "Formato de fecha"),
        ("{fecha:YYYY}", "Formato de fecha"),
        ("{consulta", "llave sin cerrar"),
        ("{filas:%d}", "Variable desconocida"),
    ],
)
def test_plantillas_no_validas(template: str, error: str) -> None:
    with pytest.raises(TemplateError, match=error):
        check(template, ["provincia"], Mode.TEXT)


# --- Opciones y direcciones ---------------------------------------------------------------------


def test_opciones_del_correo() -> None:
    opciones = EmailOptions(to=["Ana@Empresa.es", "ana@empresa.es"], bcc=["jefe@empresa.es"])
    assert opciones.to == ["ana@empresa.es"]
    assert opciones.recipients == ["ana@empresa.es", "jefe@empresa.es"]
    with pytest.raises(ValidationError):
        EmailOptions(to=[])
    with pytest.raises(ValidationError):
        EmailOptions.model_validate({"to": ["a@b.es"], "desconocida": 1})


def test_dominios_permitidos() -> None:
    abierto = MailSettings()
    assert check_addresses(abierto, ["cualquiera@fuera.com"]) == []
    cerrado = MailSettings(allowed_domains="Empresa.es, @ayto.es")  # type: ignore[arg-type]
    assert cerrado.allowed_domains == ["empresa.es", "ayto.es"]
    assert check_addresses(cerrado, ["a@empresa.es", "b@urbanismo.ayto.es"]) == []
    problemas = check_addresses(cerrado, ["c@fuera.com", "no-es-una-direccion", "d@empresa.es.x"])
    assert len(problemas) == 3
    assert "solo se puede enviar a empresa.es, ayto.es" in problemas[0]
    assert "no válida" in problemas[1]


def test_configuracion_del_correo() -> None:
    with pytest.raises(ValidationError, match="servidor y el remitente"):
        MailSettings(enabled=True)
    with pytest.raises(ValidationError, match="Remitente no válido"):
        MailSettings(from_address="sin-arroba")
    with pytest.raises(ValidationError, match="https://"):
        MailSettings(public_url="cuadro.empresa.es")
    assert MailSettings(public_url="https://cuadro.empresa.es/").public_url == (
        "https://cuadro.empresa.es"
    )


# --- Correo -------------------------------------------------------------------------------------


def _mail(port: int, **extra: object) -> MailSettings:
    values: dict[str, object] = {
        "enabled": True,
        "host": "127.0.0.1",
        "port": port,
        "security": "none",
        "from_address": "cuadro@empresa.es",
    }
    return MailSettings.model_validate(values | extra)


def test_envia_con_adjunto_y_rechaza_dominios() -> None:
    with FakeSmtp() as smtp:
        mail = _mail(smtp.port, allowed_domains="empresa.es")
        mensaje = build_message(
            mail,
            to=["ana@empresa.es"],
            subject="Ventas",
            body="Adjunto",
            attachment=Attachment("ventas.csv", b"a;b\n1;2\n", "text/csv; charset=utf-8"),
        )
        send(mail, mensaje, ["ana@empresa.es", "oculta@empresa.es"])
        with pytest.raises(MailError, match=r"solo se puede enviar a empresa\.es"):
            send(mail, mensaje, ["fuera@otra.com"])
        recibido = smtp.wait()[0]
    assert recibido.recipients == ["ana@empresa.es", "oculta@empresa.es"]
    assert "oculta" not in str(recibido.message)  # la copia oculta no va en las cabeceras
    assert recibido.attachments() == {"ventas.csv": b"a;b\n1;2\n"}
    assert '"Cuadro de mando" <cuadro@empresa.es>' in str(recibido.message["From"]) or (
        "Cuadro de mando <cuadro@empresa.es>" in str(recibido.message["From"])
    )


def test_fallos_del_servidor() -> None:
    with FakeSmtp() as smtp:
        smtp.reject("nadie@empresa.es")
        mail = _mail(smtp.port)
        mensaje = build_message(mail, to=["nadie@empresa.es"], subject="x", body="x")
        with pytest.raises(MailError, match="rechaza las direcciones") as rechazo:
            send(mail, mensaje, ["nadie@empresa.es"])
        assert not rechazo.value.retry
        with pytest.raises(MailError, match="desactivado"):
            send(_mail(smtp.port, enabled=False), mensaje, ["a@empresa.es"])
    # Servidor caído: fallo pasajero, se reintenta.
    with pytest.raises(MailError) as caido:
        send(_mail(smtp.port), mensaje, ["a@empresa.es"])
    assert caido.value.retry


def test_diagnostico_por_pasos() -> None:
    with FakeSmtp(username="cuadro", password="secreto") as smtp:
        bien = diagnose_mail(
            _mail(smtp.port, username="cuadro", password="secreto"), "a@empresa.es"
        )
        assert [s.key for s in bien.steps] == ["config", "dns", "tcp", "tls", "session", "send"]
        assert bien.ok, [(s.key, s.message) for s in bien.steps]
        assert smtp.wait()[0].subject == "Prueba del correo del cuadro de mando"

        mal = diagnose_mail(_mail(smtp.port, username="cuadro", password="otra"))
        assert mal.failure is not None
        assert (mal.failure.key, mal.failure.code) == ("session", "CORREO-auth")
        assert mal.steps[-1].status == StepStatus.SKIPPED

        fuera = diagnose_mail(_mail(smtp.port, allowed_domains="empresa.es"), "x@fuera.com")
        assert fuera.failure is not None
        assert fuera.failure.code == "CORREO-dominio"

    sin_servidor = diagnose_mail(MailSettings())
    assert sin_servidor.failure is not None
    assert sin_servidor.failure.code == "CORREO-config"


def test_starttls_con_ca_propia(tmp_path: Path) -> None:
    cert = create_server_cert(tmp_path, ["localhost", "127.0.0.1"])
    server = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server.load_cert_chain(cert.cert_file, cert.key_file)
    with FakeSmtp(tls_context=server) as smtp:
        base = {"security": "starttls", "host": "localhost"}
        sin_ca = diagnose_mail(_mail(smtp.port, **base))
        assert sin_ca.failure is not None
        assert sin_ca.failure.key == "tls"
        assert (sin_ca.failure.code or "").startswith("TLS")

        con_ca = diagnose_mail(_mail(smtp.port, **base, ca_pem=cert.ca_file.read_text()), "a@x.es")
        assert con_ca.ok, [(s.key, s.message) for s in con_ca.steps]
        assert smtp.wait()[0].recipients == ["a@x.es"]


# --- Enlaces públicos ---------------------------------------------------------------------------


def test_enlace_publico(tmp_path: Path) -> None:
    storage = Storage(pafs.LocalFileSystem(), str(tmp_path / "almacen"), atomic_rename=True)
    origen = tmp_path / "grande.csv"
    origen.write_bytes(b"x" * 100)
    run = DeliveryRun(id=7, link_downloads=0)

    enlace = links.publish(storage, run, origen, "grande.csv", days=7)
    assert len(enlace.token) >= 43  # 32 bytes en base64
    assert run.link_hash == links.token_hash(enlace.token) != enlace.token
    assert storage.exists("deliveries/7/grande.csv")
    assert run.link_path == "deliveries/7/grande.csv"
    assert links.is_live(run)

    # Otro intento sustituye el fichero y el token.
    otro = links.publish(storage, run, origen, "grande.csv", days=7)
    assert otro.token != enlace.token

    assert links.revoke(storage, run)
    assert not links.is_live(run)
    assert getattr(run, "link_path") is None  # noqa: B009 (sin el estrechamiento de mypy)
    assert not storage.exists("deliveries/7/grande.csv")
    assert not links.revoke(storage, run)
