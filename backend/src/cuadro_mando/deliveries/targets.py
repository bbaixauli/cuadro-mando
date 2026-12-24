"""Destinos de los envíos (#100): dirección y opciones por tipo, subida y diagnóstico.

Un destino (``delivery_target``) lo define la administración una vez, con su credencial, y lo
usan los envíos de cualquier consulta. Cada tipo tiene su módulo (``smb``…); aquí se valida la
dirección, se descifra la credencial y se reparte la subida o la prueba al módulo que toca.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from cuadro_mando.connections import PASSWORD_PURPOSE
from cuadro_mando.crypto import SecretBox
from cuadro_mando.db.models import DbCredential, DeliveryKind, DeliveryTarget
from cuadro_mando.deliveries import smb
from cuadro_mando.diagnostics import Diagnosis, Done, StepFailed
from cuadro_mando.diagnostics.catalog import Kind

TARGET_KINDS = frozenset({DeliveryKind.SMB})
"""Tipos de destino disponibles (FTP, SFTP y REST llegan en las fases siguientes de #100)."""


class TargetError(Exception):
    """No se ha podido entregar en el destino. ``retry``: fallo pasajero."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.retry = retry


class SmbOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    port: int = Field(default=smb.DEFAULT_PORT, ge=1, le=65535)
    encrypt: bool = Field(default=False, description="Exigir cifrado SMB 3.")


_OPTIONS: dict[DeliveryKind, type[BaseModel]] = {DeliveryKind.SMB: SmbOptions}


def check_target(
    kind: DeliveryKind, address: str, options: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """Dirección normalizada y opciones completas; ``ValueError`` con el motivo si no valen."""
    if kind not in TARGET_KINDS:
        raise ValueError(f"El tipo de destino «{kind}» aún no está disponible")
    try:
        parsed = _OPTIONS[kind].model_validate(options or {})
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise ValueError(f"Opciones no válidas: {problems}") from exc
    if kind == DeliveryKind.SMB:
        address = str(smb.SmbAddress.parse(address))
    return address, parsed.model_dump()


def secret_for(box: SecretBox, credential: DbCredential | None) -> tuple[str, str]:
    """Usuario y contraseña de la credencial del destino (``TargetError`` si no tiene)."""
    if credential is None:
        raise TargetError("El destino no tiene credencial")
    return credential.username, box.decrypt(credential.password_encrypted, PASSWORD_PURPOSE)


def _smb(
    address: str, options: dict[str, Any], username: str, password: str, timeout: int
) -> smb.SmbTarget:
    opts = SmbOptions.model_validate(options or {})
    return smb.SmbTarget(
        smb.SmbAddress.parse(address),
        username,
        password,
        port=opts.port,
        encrypt=opts.encrypt,
        timeout=timeout,
    )


def upload(  # noqa: PLR0917 (destino, credencial y fichero)
    box: SecretBox,
    target: DeliveryTarget,
    folder: Sequence[str],
    local: Path,
    name: str,
    timeout: int,
) -> str:
    """Entrega ``local`` como ``name`` en el destino (más la subcarpeta ``folder``) y devuelve
    dónde ha quedado."""
    if not target.is_active:
        raise TargetError(f"El destino «{target.name}» está desactivado")
    username, password = secret_for(box, target.credential)
    if target.kind == DeliveryKind.SMB:
        conn = _smb(target.address, target.options, username, password, timeout)
        try:
            return smb.upload(conn, folder, local, name)
        except smb.SmbError as exc:
            raise TargetError(str(exc), retry=exc.retry) from exc
    raise TargetError(f"Tipo de destino aún no disponible: {target.kind}")


def _config_failed(message: str, kind: Kind) -> Diagnosis:
    diag = Diagnosis(kind)

    def fail() -> Done:
        raise StepFailed(message)

    diag.run("config", "Configuración", fail)
    return diag


def diagnose(  # noqa: PLR0917 (lo que se prueba)
    kind: DeliveryKind,
    address: str,
    options: dict[str, Any],
    username: str,
    password: str,
    timeout: int,
) -> Diagnosis:
    """Prueba por pasos de un destino (guardado o con los valores del formulario)."""
    try:
        address, options = check_target(kind, address, options)
    except ValueError as exc:
        return _config_failed(str(exc), Kind.NETWORK)
    if kind == DeliveryKind.SMB:
        return smb.diagnose(_smb(address, options, username, password, timeout))
    return _config_failed(f"Tipo de destino aún no disponible: {kind}", Kind.NETWORK)
