"""Destinos de los envíos (#100): direcciones SMB, subcarpetas y opciones por tipo."""

from __future__ import annotations

import datetime as dt

import pytest

from cuadro_mando.db.models import DeliveryKind
from cuadro_mando.deliveries.options import CommonOptions, EmailOptions, FileOptions
from cuadro_mando.deliveries.service import options_model
from cuadro_mando.deliveries.smb import SmbAddress
from cuadro_mando.deliveries.targets import check_target, diagnose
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
    with pytest.raises(ValueError, match="aún no está disponible"):
        check_target(DeliveryKind.EMAIL, "x", {})


def test_probar_destino_con_direccion_no_valida() -> None:
    diag = diagnose(DeliveryKind.SMB, "nas/datos", {}, "u", "p", 1)
    assert not diag.ok
    assert [s.key for s in diag.steps] == ["config"]
    assert diag.steps[0].status == StepStatus.FAILED
