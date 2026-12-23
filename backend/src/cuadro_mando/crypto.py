"""Cifrado de secretos con AES-256-GCM y clave maestra externa.

Formato del texto cifrado: ``v1.<id de clave>.<base64url(nonce ‖ cifrado ‖ etiqueta)>``. El id de
clave (8 hex del SHA-256 de la clave) permite descifrar con la clave correcta durante una rotación.
El *propósito* (p. ej. ``db_credential.password``) va como datos asociados: un texto cifrado no se
puede reutilizar en otro campo.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
from dataclasses import dataclass
from http import HTTPStatus

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from cuadro_mando.api.errors import AppError
from cuadro_mando.config import SecretsSettings

VERSION = "v1"
KEY_BYTES = 32
NONCE_BYTES = 12


class SecretsNotConfiguredError(AppError):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "secrets_not_configured"

    def __init__(self) -> None:
        super().__init__(
            "No hay clave maestra para cifrar secretos (CM_SECRETS__MASTER_KEY o "
            "CM_SECRETS__MASTER_KEY_FILE). Contacta con un administrador."
        )


class SecretDecryptionError(AppError):
    status_code = HTTPStatus.INTERNAL_SERVER_ERROR
    code = "secret_decryption_failed"

    def __init__(self, reason: str) -> None:
        super().__init__(f"No se puede descifrar un secreto guardado: {reason}")


def parse_key(value: str) -> bytes:
    """Clave en base64 (estándar o url-safe) que debe ocupar 32 bytes."""
    text = value.strip()
    try:
        key = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("La clave maestra no es base64 válido") from exc
    if len(key) != KEY_BYTES:
        raise ValueError(f"La clave maestra debe tener {KEY_BYTES} bytes (tiene {len(key)})")
    return key


def key_id(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()[:8]


def generate_key() -> str:
    return base64.b64encode(os.urandom(KEY_BYTES)).decode()


@dataclass(frozen=True, slots=True)
class SecretBox:
    """Cifra con la clave actual y descifra con la actual o con cualquiera de las anteriores."""

    current: bytes | None
    keys: dict[str, bytes]

    @classmethod
    def from_settings(cls, settings: SecretsSettings) -> SecretBox:
        raw = settings.current_key()
        current = parse_key(raw) if raw else None
        keys = {
            key_id(k): k for k in (parse_key(p.get_secret_value()) for p in settings.previous_keys)
        }
        if current is not None:
            keys[key_id(current)] = current
        return cls(current=current, keys=keys)

    @property
    def configured(self) -> bool:
        return self.current is not None

    @property
    def current_key_id(self) -> str | None:
        return key_id(self.current) if self.current else None

    def encrypt(self, plaintext: str, purpose: str) -> str:
        if self.current is None:
            raise SecretsNotConfiguredError
        nonce = os.urandom(NONCE_BYTES)
        data = AESGCM(self.current).encrypt(nonce, plaintext.encode(), purpose.encode())
        payload = base64.urlsafe_b64encode(nonce + data).decode().rstrip("=")
        return f"{VERSION}.{key_id(self.current)}.{payload}"

    def decrypt(self, token: str, purpose: str) -> str:
        try:
            version, kid, payload = token.split(".", 2)
        except ValueError:
            raise SecretDecryptionError("formato desconocido") from None
        if version != VERSION:
            raise SecretDecryptionError(f"versión {version!r} desconocida")
        key = self.keys.get(kid)
        if key is None:
            if self.current is None:
                raise SecretsNotConfiguredError
            raise SecretDecryptionError(
                f"falta la clave {kid} (¿se quitó de CM_SECRETS__PREVIOUS_KEYS antes de rotar?)"
            )
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        try:
            plain = AESGCM(key).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], purpose.encode())
        except InvalidTag:
            raise SecretDecryptionError("datos alterados o propósito incorrecto") from None
        return plain.decode()

    def needs_rotation(self, token: str) -> bool:
        """El texto está cifrado con una clave que no es la actual."""
        parts = token.split(".", 2)
        return len(parts) != 3 or parts[1] != self.current_key_id  # noqa: PLR2004
