"""Destinos de los envíos (#100): direcciones SMB, subcarpetas y opciones por tipo."""

from __future__ import annotations

import datetime as dt

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from cuadro_mando.db.models import CredentialKind, DbCredential, DeliveryKind
from cuadro_mando.deliveries.ftp import FtpAddress
from cuadro_mando.deliveries.options import CommonOptions, EmailOptions, FileOptions
from cuadro_mando.deliveries.service import options_model
from cuadro_mando.deliveries.sftp import SftpAddress, load_key
from cuadro_mando.deliveries.smb import SmbAddress
from cuadro_mando.deliveries.targets import Secret, check_credential, check_target, diagnose
from cuadro_mando.deliveries.templates import (
    TemplateContext,
    TemplateError,
    check_folder,
    render_folder,
)
from cuadro_mando.diagnostics import StepStatus

CTX = TemplateContext(
    query="Ventas",
    when=dt.datetime(2026, 12, 24, 9, 30, tzinfo=dt.UTC),
    rows=3,
    params={"provincia": "València/../Alacant", "anio": 2026},
)


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (r"\\nas\datos", SmbAddress("nas", "datos")),
        (
            r"\\nas.empresa.es\datos\informes\ventas\\",
            SmbAddress("nas.empresa.es", "datos", ("informes", "ventas")),
        ),
        ("//10.0.0.5/datos/informes", SmbAddress("10.0.0.5", "datos", ("informes",))),
    ],
)
def test_direccion_smb(valor: str, esperado: SmbAddress) -> None:
    assert SmbAddress.parse(valor) == esperado


@pytest.mark.parametrize(
    "valor", [r"\\nas", "nas\\datos", r"\\nas\datos\..\otro", r"\\nas\da:tos", "smb://nas/datos"]
)
def test_direccion_smb_no_valida(valor: str) -> None:
    with pytest.raises(ValueError, match=r"dirección|no válido"):
        SmbAddress.parse(valor)


def test_ruta_unc() -> None:
    direccion = SmbAddress.parse("//nas/datos/informes")
    assert str(direccion) == r"\\nas\datos\informes"
    assert direccion.path("2026", "a.csv") == r"\\nas\datos\informes\2026\a.csv"


def test_subcarpeta_no_puede_salir_de_la_carpeta() -> None:
    assert render_folder("ventas/{param.provincia}/{fecha:%Y}", CTX) == [
        "ventas",
        "València-.-Alacant",
        "2026",
    ]
    assert render_folder("../../{param.anio}\\.\\", CTX) == ["2026"]
    assert render_folder("", CTX) == []


def test_subcarpeta_con_variable_desconocida() -> None:
    with pytest.raises(TemplateError, match="parámetro"):
        check_folder("{param.municipio}", ["provincia"])
    with pytest.raises(TemplateError, match="llave"):
        check_folder("ventas/{fecha", [])
    check_folder("ventas/{param.provincia}", ["provincia"])


def test_opciones_por_tipo() -> None:
    assert options_model(DeliveryKind.EMAIL) is EmailOptions
    assert options_model(DeliveryKind.SMB) is FileOptions
    assert options_model(DeliveryKind.REST) is CommonOptions
    assert FileOptions.model_validate({"folder": " informes "}).folder == "informes"


def test_destino_smb_normalizado() -> None:
    direccion, opciones = check_target(DeliveryKind.SMB, "//nas/datos/", {})
    assert direccion == r"\\nas\datos"
    assert opciones == {"port": 445, "encrypt": False}
    with pytest.raises(ValueError, match="Opciones no válidas"):
        check_target(DeliveryKind.SMB, r"\\nas\datos", {"puerto": 1})
    with pytest.raises(ValueError, match="no es un tipo de destino"):
        check_target(DeliveryKind.EMAIL, "x", {})


def test_probar_destino_con_direccion_no_valida() -> None:
    diag = diagnose(DeliveryKind.SMB, "nas/datos", {}, Secret("u", "p"), 1)
    assert not diag.ok
    assert [s.key for s in diag.steps] == ["config"]
    assert diag.steps[0].status == StepStatus.FAILED


# --- FTP y SFTP ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("ftp://ftp.empresa.es", FtpAddress("ftp.empresa.es")),
        (
            "ftp://ftp.empresa.es:2121/datos/ventas/",
            FtpAddress("ftp.empresa.es", 2121, ("datos", "ventas")),
        ),
    ],
)
def test_direccion_ftp(valor: str, esperado: FtpAddress) -> None:
    assert FtpAddress.parse(valor) == esperado


@pytest.mark.parametrize(
    "valor",
    ["sftp://a/b", "ftp://usuario:clave@a/b", "ftp:///b", "ftp://a/b/../c", "ftp://a/b?x=1"],
)
def test_direccion_ftp_no_valida(valor: str) -> None:
    with pytest.raises(ValueError, match=r"dirección|no válido"):
        FtpAddress.parse(valor)


def test_direccion_sftp() -> None:
    direccion = SftpAddress.parse("sftp://sftp.empresa.es/entrada/ventas")
    assert direccion == SftpAddress("sftp.empresa.es", 22, ("entrada", "ventas"))
    assert str(direccion) == "sftp://sftp.empresa.es/entrada/ventas"
    assert direccion.path("x.csv") == "entrada/ventas/x.csv"
    assert SftpAddress.parse("sftp://h:2222").path() == "."
    with pytest.raises(ValueError, match="dirección"):
        SftpAddress.parse("ftp://h/x")


def _clave(cifrada: bool, formato: serialization.PrivateFormat) -> str:
    cifrado: serialization.KeySerializationEncryption = (
        serialization.BestAvailableEncryption(b"frase") if cifrada else serialization.NoEncryption()
    )
    clave = ec.generate_private_key(ec.SECP256R1())
    return clave.private_bytes(serialization.Encoding.PEM, formato, cifrado).decode()


@pytest.mark.parametrize(
    "formato",
    [
        serialization.PrivateFormat.OpenSSH,
        serialization.PrivateFormat.PKCS8,
        serialization.PrivateFormat.TraditionalOpenSSL,
    ],
)
def test_clave_privada_en_cualquier_formato(formato: serialization.PrivateFormat) -> None:
    assert load_key(_clave(False, formato), None).get_name() == "ecdsa-sha2-nistp256"
    assert load_key(_clave(True, formato), "frase").get_name() == "ecdsa-sha2-nistp256"


def test_clave_privada_con_problemas() -> None:
    cifrada = _clave(True, serialization.PrivateFormat.OpenSSH)
    with pytest.raises(ValueError, match="falta la frase de paso"):
        load_key(cifrada, None)
    with pytest.raises(ValueError, match="frase de paso no es la buena"):
        load_key(cifrada, "otra")
    with pytest.raises(ValueError, match="no está cifrada"):
        load_key(_clave(False, serialization.PrivateFormat.OpenSSH), "frase")
    # Partida para que los detectores de claves no la tomen por una de verdad.
    tipo = "PRIVATE"
    with pytest.raises(ValueError, match="No es una clave privada"):
        load_key(f"-----BEGIN {tipo} KEY-----\nAAAA\n-----END {tipo} KEY-----", None)


def test_opciones_de_ftp_y_sftp() -> None:
    _, opciones = check_target(DeliveryKind.FTP, "ftp://h/x", {})
    assert opciones == {"tls": True, "tls_verify": True, "ca_pem": None, "passive": True}
    huella = "SHA256:" + "A" * 43
    _, opciones = check_target(DeliveryKind.SFTP, "sftp://h/x", {"host_key": f" {huella} "})
    assert opciones == {"host_key": huella}
    with pytest.raises(ValueError, match="host_key"):
        check_target(DeliveryKind.SFTP, "sftp://h/x", {"host_key": "MD5:aa:bb"})


def test_clave_ssh_solo_en_sftp() -> None:
    clave = DbCredential(name="Clave", kind=CredentialKind.SSH_KEY, username="u")
    check_credential(DeliveryKind.SFTP, clave, {})
    for tipo in (DeliveryKind.SMB, DeliveryKind.FTP):
        with pytest.raises(ValueError, match="solo sirve para destinos SFTP"):
            check_credential(tipo, clave, {})
    check_credential(DeliveryKind.SMB, DbCredential(name="C", kind=CredentialKind.PASSWORD), {})
