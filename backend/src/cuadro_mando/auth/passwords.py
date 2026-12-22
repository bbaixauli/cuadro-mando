"""Hash de contraseñas (Argon2id) y política de contraseñas."""

from __future__ import annotations

import string
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from cuadro_mando.config import AuthSettings

MAX_PASSWORD_LENGTH = 256

# Contraseñas muy comunes (además de la longitud y variedad mínimas).
_COMMON = frozenset(
    {
        "password",
        "contraseña",
        "contrasena",
        "123456789012",
        "qwertyuiop12",
        "administrador",
        "administrator",
        "passw0rd1234",
        "password1234",
        "bienvenido123",
        "welcome12345",
    }
)


@lru_cache
def _hasher() -> PasswordHasher:
    # Parámetros por defecto de argon2-cffi (RFC 9106, perfil de memoria reducida).
    return PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher().hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher().verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher().check_needs_rehash(password_hash)


@lru_cache
def dummy_hash() -> str:
    """Hash para verificar cuando el usuario no existe y no revelarlo por el tiempo de respuesta."""
    return hash_password("contraseña-ficticia-para-igualar-tiempos")


def _classes(password: str) -> int:
    checks = (
        any(c.islower() for c in password),
        any(c.isupper() for c in password),
        any(c in string.digits for c in password),
        any(not c.isalnum() for c in password),
    )
    return sum(checks)


def password_problems(password: str, settings: AuthSettings, username: str = "") -> list[str]:
    """Incumplimientos de la política (mensajes para el usuario); vacío si es válida."""
    problems = []
    if len(password) < settings.password_min_length:
        problems.append(f"Debe tener al menos {settings.password_min_length} caracteres.")
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append(f"No puede superar {MAX_PASSWORD_LENGTH} caracteres.")
    if _classes(password) < settings.password_min_classes:
        problems.append(
            f"Debe combinar al menos {settings.password_min_classes} tipos de carácter "
            "(minúsculas, mayúsculas, dígitos y otros símbolos)."
        )
    if username and username.lower() in password.lower():
        problems.append("No puede contener el nombre de usuario.")
    if password.lower() in _COMMON:
        problems.append("Es una contraseña demasiado común.")
    return problems
