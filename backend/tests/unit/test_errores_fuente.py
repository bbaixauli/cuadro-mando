"""Mensajes de los errores de las fuentes: la causa real no se pierde."""

from __future__ import annotations

import pytest

from cuadro_mando.connectors.errors import MAX_MESSAGE, SourceError, describe


def test_oracle_conserva_la_causa_de_la_segunda_linea() -> None:
    exc = RuntimeError(
        "DPY-6005: cannot connect to database (CONNECTION_ID=abc).\n[Errno 111] Connection refused"
    )
    exc.__cause__ = ConnectionRefusedError(111, "Connection refused")
    assert SourceError(exc).message == (
        "Error de la base de datos de origen: DPY-6005: cannot connect to database "
        "(CONNECTION_ID=abc). [Errno 111] Connection refused"
    )


def test_anade_causas_encadenadas_que_no_estaban() -> None:
    exc = RuntimeError("DPY-6005: cannot connect to database")
    exc.__cause__ = TimeoutError("timed out")
    assert describe(exc) == "DPY-6005: cannot connect to database — timed out"


def test_no_se_repite_ni_entra_en_bucle() -> None:
    exc = RuntimeError("fallo")
    exc.__cause__ = exc
    assert describe(exc) == "fallo"


@pytest.mark.parametrize("exc", [RuntimeError(""), RuntimeError("   \n ")])
def test_sin_mensaje_usa_el_tipo(exc: BaseException) -> None:
    assert describe(exc) == "RuntimeError"


def test_limita_la_longitud() -> None:
    assert len(describe(RuntimeError("x" * 5000))) == MAX_MESSAGE
