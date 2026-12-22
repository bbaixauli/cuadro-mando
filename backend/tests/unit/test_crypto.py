from __future__ import annotations

import base64
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from cuadro_mando.config import SecretsSettings
from cuadro_mando.crypto import (
    SecretBox,
    SecretDecryptionError,
    SecretsNotConfiguredError,
    generate_key,
    key_id,
    parse_key,
)

CLAVE_A = generate_key()
CLAVE_B = generate_key()


def _box(master: str | None, *previous: str) -> SecretBox:
    return SecretBox.from_settings(
        SecretsSettings(
            master_key=SecretStr(master) if master else None,
            previous_keys=[SecretStr(p) for p in previous],
        )
    )


def test_cifra_y_descifra() -> None:
    box = _box(CLAVE_A)

    cifrado = box.encrypt("contraseña-ñ", "prueba")

    assert cifrado.startswith(f"v1.{key_id(parse_key(CLAVE_A))}.")
    assert "contraseña" not in cifrado
    assert box.decrypt(cifrado, "prueba") == "contraseña-ñ"


def test_cada_cifrado_usa_un_nonce_distinto() -> None:
    box = _box(CLAVE_A)

    assert box.encrypt("x", "prueba") != box.encrypt("x", "prueba")


def test_el_proposito_forma_parte_del_cifrado() -> None:
    box = _box(CLAVE_A)
    cifrado = box.encrypt("x", "campo.a")

    with pytest.raises(SecretDecryptionError, match="propósito"):
        box.decrypt(cifrado, "campo.b")


def test_detecta_datos_alterados() -> None:
    box = _box(CLAVE_A)
    version, kid, payload = box.encrypt("secreto", "prueba").split(".")
    alterado = payload[:-2] + ("AA" if payload[-2:] != "AA" else "BB")

    with pytest.raises(SecretDecryptionError):
        box.decrypt(f"{version}.{kid}.{alterado}", "prueba")


def test_formato_desconocido() -> None:
    box = _box(CLAVE_A)

    with pytest.raises(SecretDecryptionError, match="formato"):
        box.decrypt("texto-plano", "prueba")
    with pytest.raises(SecretDecryptionError, match="versión"):
        box.decrypt("v9.abc.def", "prueba")


def test_rotacion_descifra_con_la_clave_anterior_y_cifra_con_la_nueva() -> None:
    antiguo = _box(CLAVE_A).encrypt("secreto", "prueba")
    box = _box(CLAVE_B, CLAVE_A)

    assert box.needs_rotation(antiguo)
    assert box.decrypt(antiguo, "prueba") == "secreto"
    nuevo = box.encrypt("secreto", "prueba")
    assert not box.needs_rotation(nuevo)
    assert box.current_key_id == key_id(parse_key(CLAVE_B))


def test_sin_la_clave_anterior_no_descifra() -> None:
    antiguo = _box(CLAVE_A).encrypt("secreto", "prueba")

    with pytest.raises(SecretDecryptionError, match="falta la clave"):
        _box(CLAVE_B).decrypt(antiguo, "prueba")


def test_sin_clave_maestra() -> None:
    box = _box(None)

    assert not box.configured
    with pytest.raises(SecretsNotConfiguredError):
        box.encrypt("x", "prueba")


def test_acepta_base64_url_safe_y_sin_relleno() -> None:
    raw = bytes(range(32))
    url_safe = base64.urlsafe_b64encode(raw).decode().rstrip("=")

    assert parse_key(url_safe) == raw


@pytest.mark.parametrize("valor", ["corta", base64.b64encode(b"x" * 16).decode()])
def test_rechaza_claves_que_no_son_de_32_bytes(valor: str) -> None:
    with pytest.raises(ValueError, match="clave maestra"):
        parse_key(valor)


def test_clave_desde_fichero(tmp_path: Path) -> None:
    fichero = tmp_path / "clave"
    fichero.write_text(CLAVE_A + "\n")

    box = SecretBox.from_settings(SecretsSettings(master_key_file=fichero))

    assert box.current_key_id == key_id(parse_key(CLAVE_A))


def test_clave_y_fichero_a_la_vez_es_un_error(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="no ambas"):
        SecretsSettings(master_key=SecretStr(CLAVE_A), master_key_file=tmp_path / "clave")


def test_claves_anteriores_separadas_por_comas(monkeypatch: pytest.MonkeyPatch) -> None:
    from cuadro_mando.config import Settings  # noqa: PLC0415

    monkeypatch.setenv("CM_SECRETS__PREVIOUS_KEYS", f"{CLAVE_A}, {CLAVE_B}")

    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert [k.get_secret_value() for k in settings.secrets.previous_keys] == [CLAVE_A, CLAVE_B]
