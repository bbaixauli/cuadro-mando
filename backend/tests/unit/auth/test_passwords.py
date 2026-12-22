import pytest

from cuadro_mando.auth.passwords import (
    hash_password,
    needs_rehash,
    password_problems,
    verify_password,
)
from cuadro_mando.config import AuthSettings

SETTINGS = AuthSettings(password_min_length=12, password_min_classes=3)


def test_hash_argon2id_y_verificacion() -> None:
    h = hash_password("Correcta-Caballo-9")

    assert h.startswith("$argon2id$")
    assert verify_password(h, "Correcta-Caballo-9")
    assert not verify_password(h, "correcta-caballo-9")
    assert not needs_rehash(h)


def test_cada_hash_usa_sal_distinta() -> None:
    assert hash_password("Igual-Igual-123") != hash_password("Igual-Igual-123")


def test_hash_invalido_no_verifica() -> None:
    assert not verify_password("no-es-un-hash", "x")


@pytest.mark.parametrize(
    ("password", "fragmento"),
    [
        ("Corta-1", "al menos 12"),
        ("solominusculas", "tipos de carácter"),
        ("Contiene-Ana-2026", "nombre de usuario"),
        ("x" * 257, "No puede superar"),
    ],
)
def test_politica_rechaza(password: str, fragmento: str) -> None:
    problems = password_problems(password, SETTINGS, username="ana")

    assert any(fragmento in p for p in problems), problems


def test_politica_acepta_contrasena_valida() -> None:
    assert password_problems("Tres-Tipos-de-Caracter-9", SETTINGS, username="ana") == []


def test_politica_configurable() -> None:
    relajada = AuthSettings(password_min_length=4, password_min_classes=0)

    assert password_problems("abcd", relajada) == []
