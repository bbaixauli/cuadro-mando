"""Destinos de los envíos (#100): dirección y opciones por tipo, subida y diagnóstico.

Un destino (``delivery_target``) lo define la administración una vez, con su credencial, y lo
usan los envíos de cualquier consulta. Cada tipo tiene su módulo (``smb``, ``ftp``, ``sftp``…);
aquí se valida la dirección, se descifra la credencial y se reparte la subida o la prueba al
módulo que toca.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from cuadro_mando.connections import PASSWORD_PURPOSE, private_key_of
from cuadro_mando.crypto import SecretBox
from cuadro_mando.db.models import CredentialKind, DbCredential, DeliveryKind, DeliveryTarget
from cuadro_mando.deliveries import ftp, sftp, smb
from cuadro_mando.diagnostics import Diagnosis, Done, StepFailed
from cuadro_mando.diagnostics.catalog import Kind

TARGET_KINDS = frozenset({DeliveryKind.SMB, DeliveryKind.FTP, DeliveryKind.SFTP})
"""Tipos de destino disponibles (REST llega en la fase 4 de #100)."""

Connection = smb.SmbTarget | ftp.FtpTarget | sftp.SftpTarget


class TargetError(Exception):
    """No se ha podido entregar en el destino. ``retry``: fallo pasajero."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.retry = retry


class SmbOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    port: int = Field(default=smb.DEFAULT_PORT, ge=1, le=65535)
    encrypt: bool = Field(default=False, description="Exigir cifrado SMB 3.")


class FtpOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tls: bool = Field(default=True, description="TLS explícito (FTPS); sin él, todo va en claro.")
    tls_verify: bool = Field(default=True, description="Verificar el certificado del servidor.")
    ca_pem: Annotated[str, StringConstraints(max_length=65536)] | None = Field(
        default=None, description="CA propia (PEM) del certificado del servidor."
    )
    passive: bool = Field(default=True, description="Modo pasivo.")


HOST_KEY = re.compile(r"^SHA256:[A-Za-z0-9+/]{43}=?$")


class SftpOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host_key: Annotated[str, StringConstraints(strip_whitespace=True, pattern=HOST_KEY)] | None = (
        Field(
            default=None,
            description="Huella aceptada del servidor (SHA256:…). Sin ella no se entrega nada.",
        )
    )


_OPTIONS: dict[DeliveryKind, type[BaseModel]] = {
    DeliveryKind.SMB: SmbOptions,
    DeliveryKind.FTP: FtpOptions,
    DeliveryKind.SFTP: SftpOptions,
}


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
    elif kind == DeliveryKind.FTP:
        address = str(ftp.FtpAddress.parse(address))
    else:
        address = str(sftp.SftpAddress.parse(address))
    return address, parsed.model_dump()


@dataclass(frozen=True, slots=True)
class Secret:
    username: str
    password: str
    """Contraseña, o frase de paso de la clave (vacía si no tiene)."""
    private_key: str | None = None


def check_credential(kind: DeliveryKind, credential: DbCredential) -> None:
    """``ValueError`` si la credencial no sirve para ese tipo (la clave SSH, solo en SFTP)."""
    if credential.kind == CredentialKind.SSH_KEY and kind != DeliveryKind.SFTP:
        raise ValueError(
            f"La credencial «{credential.name}» es una clave SSH: solo sirve para destinos SFTP"
        )


def secret_for(box: SecretBox, credential: DbCredential | None, kind: DeliveryKind) -> Secret:
    """Usuario, contraseña y clave de la credencial (``TargetError`` si falta o no sirve)."""
    if credential is None:
        raise TargetError("El destino no tiene credencial")
    try:
        check_credential(kind, credential)
    except ValueError as exc:
        raise TargetError(str(exc)) from exc
    return Secret(
        credential.username,
        box.decrypt(credential.password_encrypted, PASSWORD_PURPOSE),
        private_key_of(box, credential),
    )


def connection(
    kind: DeliveryKind, address: str, options: dict[str, Any], secret: Secret, timeout: int
) -> Connection:
    """Lo que necesita el módulo del tipo para conectar (dirección y opciones ya validadas)."""
    if kind == DeliveryKind.SMB:
        s = SmbOptions.model_validate(options or {})
        return smb.SmbTarget(
            smb.SmbAddress.parse(address),
            secret.username,
            secret.password,
            port=s.port,
            encrypt=s.encrypt,
            timeout=timeout,
        )
    if kind == DeliveryKind.FTP:
        f = FtpOptions.model_validate(options or {})
        return ftp.FtpTarget(
            ftp.FtpAddress.parse(address),
            secret.username,
            secret.password,
            tls=f.tls,
            tls_verify=f.tls_verify,
            ca_pem=f.ca_pem,
            passive=f.passive,
            timeout=timeout,
        )
    if kind == DeliveryKind.SFTP:
        o = SftpOptions.model_validate(options or {})
        return sftp.SftpTarget(
            sftp.SftpAddress.parse(address),
            secret.username,
            password=secret.password or None,
            private_key=secret.private_key,
            host_key=o.host_key,
            timeout=timeout,
        )
    raise TargetError(f"Tipo de destino aún no disponible: {kind}")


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
    kind = DeliveryKind(target.kind)
    conn = connection(
        kind, target.address, target.options, secret_for(box, target.credential, kind), timeout
    )
    try:
        if isinstance(conn, smb.SmbTarget):
            return smb.upload(conn, folder, local, name)
        if isinstance(conn, ftp.FtpTarget):
            return ftp.upload(conn, folder, local, name)
        return sftp.upload(conn, folder, local, name)
    except (smb.SmbError, ftp.FtpError, sftp.SftpError) as exc:
        raise TargetError(str(exc), retry=exc.retry) from exc


def _config_failed(message: str) -> Diagnosis:
    diag = Diagnosis(Kind.NETWORK)

    def fail() -> Done:
        raise StepFailed(message)

    diag.run("config", "Configuración", fail)
    return diag


def diagnose(
    kind: DeliveryKind, address: str, options: dict[str, Any], secret: Secret, timeout: int
) -> Diagnosis:
    """Prueba por pasos de un destino (guardado o con los valores del formulario)."""
    try:
        address, options = check_target(kind, address, options)
    except ValueError as exc:
        return _config_failed(str(exc))
    conn = connection(kind, address, options, secret, timeout)
    if isinstance(conn, smb.SmbTarget):
        return smb.diagnose(conn)
    if isinstance(conn, ftp.FtpTarget):
        return ftp.diagnose(conn)
    return sftp.diagnose(conn)
