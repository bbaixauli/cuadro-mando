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
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from cuadro_mando.connections import PASSWORD_PURPOSE, private_key_of
from cuadro_mando.connectors.rest import RestAuth
from cuadro_mando.crypto import SecretBox
from cuadro_mando.db.models import CredentialKind, DbCredential, DeliveryKind, DeliveryTarget
from cuadro_mando.deliveries import ftp, rest, sftp, smb
from cuadro_mando.diagnostics import Diagnosis, Done, StepFailed
from cuadro_mando.diagnostics.catalog import Kind

TARGET_KINDS = frozenset({DeliveryKind.SMB, DeliveryKind.FTP, DeliveryKind.SFTP, DeliveryKind.REST})
"""Tipos de destino."""

FOLDER_KINDS = frozenset({DeliveryKind.SMB, DeliveryKind.FTP, DeliveryKind.SFTP})
"""Destinos con carpetas: el envío puede añadir una subcarpeta."""

Connection = smb.SmbTarget | ftp.FtpTarget | sftp.SftpTarget | rest.RestTarget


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


TOKEN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
"""Nombre de cabecera o de campo HTTP."""
HttpUrl = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=r"^https?://\S+$")
]
PEM = Annotated[str, StringConstraints(max_length=65536)]


class RestOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: Literal["POST", "PUT"] = "POST"
    body: Literal["multipart", "file"] = Field(
        default="multipart",
        description="«multipart»: el fichero en un campo de formulario; «file»: el fichero es "
        "el cuerpo de la petición (con Content-Type y Content-Disposition).",
    )
    field_name: Annotated[str, StringConstraints(max_length=100, pattern=TOKEN)] = Field(
        default="file", description="Campo del formulario en multipart."
    )
    auth: RestAuth = RestAuth.NONE
    api_key_name: Annotated[str, StringConstraints(max_length=100, pattern=TOKEN)] = "X-API-Key"
    api_key_in: Literal["header", "query"] = "header"
    token_url: HttpUrl | None = Field(default=None, description="URL del token OAuth2.")
    scope: Annotated[str, StringConstraints(max_length=500)] | None = None
    headers: dict[str, Annotated[str, StringConstraints(max_length=2000)]] = Field(
        default_factory=dict, max_length=30, description="Cabeceras fijas."
    )
    proxy: HttpUrl | None = None
    tls_verify: bool = True
    ca_pem: PEM | None = None
    test_path: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = (
        Field(
            default=None,
            description="Ruta desde la raíz del servidor (/api/salud) que se pide con GET al "
            "probar el destino. Sin ella, la prueba no llega a hacer ninguna petición.",
        )
    )
    timeout_seconds: int = Field(default=120, ge=5, le=900)

    @field_validator("headers")
    @classmethod
    def _header_names(cls, value: dict[str, str]) -> dict[str, str]:
        bad = [name for name in value if not TOKEN.match(name)]
        if bad:
            raise ValueError(f"Nombre de cabecera no válido: {', '.join(bad)}")
        return value

    @model_validator(mode="after")
    def _token_url(self) -> Self:
        if self.auth == RestAuth.OAUTH2 and not self.token_url:
            raise ValueError("Con OAuth2 hace falta la URL del token")
        return self


_OPTIONS: dict[DeliveryKind, type[BaseModel]] = {
    DeliveryKind.SMB: SmbOptions,
    DeliveryKind.FTP: FtpOptions,
    DeliveryKind.SFTP: SftpOptions,
    DeliveryKind.REST: RestOptions,
}


def check_target(
    kind: DeliveryKind, address: str, options: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """Dirección normalizada y opciones completas; ``ValueError`` con el motivo si no valen."""
    if kind not in TARGET_KINDS:
        raise ValueError(f"«{kind}» no es un tipo de destino")
    try:
        parsed = _OPTIONS[kind].model_validate(options or {})
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise ValueError(f"Opciones no válidas: {problems}") from exc
    if kind == DeliveryKind.SMB:
        address = str(smb.SmbAddress.parse(address))
    elif kind == DeliveryKind.FTP:
        address = str(ftp.FtpAddress.parse(address))
    elif kind == DeliveryKind.SFTP:
        address = str(sftp.SftpAddress.parse(address))
    else:
        parsed_address = rest.RestAddress.parse(address)
        rest.probe_url(parsed_address, getattr(parsed, "test_path", None))
        address = str(parsed_address)
    return address, parsed.model_dump()


@dataclass(frozen=True, slots=True)
class Secret:
    username: str
    password: str
    """Contraseña, o frase de paso de la clave (vacía si no tiene)."""
    private_key: str | None = None


def needs_credential(kind: DeliveryKind, options: dict[str, Any]) -> bool:
    """Todos los destinos llevan credencial salvo los REST sin autenticación."""
    return kind != DeliveryKind.REST or (options or {}).get("auth", RestAuth.NONE) != RestAuth.NONE


def check_credential(
    kind: DeliveryKind, credential: DbCredential | None, options: dict[str, Any]
) -> None:
    """``ValueError`` si falta la credencial o no sirve para ese tipo (la clave SSH, solo en
    SFTP)."""
    if credential is None:
        if needs_credential(kind, options):
            raise ValueError("Elige la credencial del destino")
        return
    if credential.kind == CredentialKind.SSH_KEY and kind != DeliveryKind.SFTP:
        raise ValueError(
            f"La credencial «{credential.name}» es una clave SSH: solo sirve para destinos SFTP"
        )


def secret_for(
    box: SecretBox, credential: DbCredential | None, kind: DeliveryKind, options: dict[str, Any]
) -> Secret:
    """Usuario, contraseña y clave de la credencial (``TargetError`` si falta o no sirve)."""
    try:
        check_credential(kind, credential, options)
    except ValueError as exc:
        raise TargetError(str(exc)) from exc
    if credential is None:
        return Secret("", "")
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
    if kind == DeliveryKind.REST:
        r = RestOptions.model_validate(options or {})
        return rest.RestTarget(
            rest.RestAddress.parse(address),
            method=r.method,
            body=r.body,
            field_name=r.field_name,
            auth=r.auth,
            username=secret.username or None,
            secret=secret.password or None,
            api_key_name=r.api_key_name,
            api_key_in=r.api_key_in,
            token_url=r.token_url,
            scope=r.scope,
            headers=r.headers,
            proxy=r.proxy,
            tls_verify=r.tls_verify,
            ca_pem=r.ca_pem,
            test_path=r.test_path,
            # La subida puede tardar más que una conexión: el destino dice cuánto esperar.
            timeout=max(timeout, r.timeout_seconds),
        )
    raise TargetError(f"Tipo de destino no disponible: {kind}")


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
    secret = secret_for(box, target.credential, kind, target.options)
    conn = connection(kind, target.address, target.options, secret, timeout)
    try:
        if isinstance(conn, smb.SmbTarget):
            return smb.upload(conn, folder, local, name)
        if isinstance(conn, ftp.FtpTarget):
            return ftp.upload(conn, folder, local, name)
        if isinstance(conn, sftp.SftpTarget):
            return sftp.upload(conn, folder, local, name)
        return rest.upload(conn, local, name)
    except (smb.SmbError, ftp.FtpError, sftp.SftpError, rest.RestTargetError) as exc:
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
    if isinstance(conn, sftp.SftpTarget):
        return sftp.diagnose(conn)
    return rest.diagnose(conn)
