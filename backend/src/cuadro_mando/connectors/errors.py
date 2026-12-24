"""Errores de las fuentes de datos expuestos por la API."""

from __future__ import annotations

import re
from http import HTTPStatus

from cuadro_mando.api.errors import AppError


class SourceError(AppError):
    """La BBDD de origen ha devuelto un error o no responde (502)."""

    status_code = HTTPStatus.BAD_GATEWAY
    code = "source_error"

    def __init__(self, exc: BaseException) -> None:
        from cuadro_mando.connectors.rest import RestError  # noqa: PLC0415 (evita el ciclo)

        if isinstance(exc, RestError):
            super().__init__(f"Error de la fuente REST: {describe(exc)}")
        else:
            super().__init__(f"Error de la base de datos de origen: {describe(exc)}")


MAX_MESSAGE = 1000


def describe(exc: BaseException) -> str:
    """Mensaje completo en una línea: todas sus líneas y las causas encadenadas que añadan algo.

    Los drivers ponen la causa real en líneas siguientes o en ``__cause__`` (python-oracledb:
    ``DPY-6005: cannot connect to database…`` y debajo ``[Errno 111] Connection refused``).
    """
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        text = re.sub(r"\s+", " ", str(current)).strip() or type(current).__name__
        if not any(text in part for part in parts):
            parts.append(text)
        current = current.__cause__ or current.__context__
    message = " — ".join(parts)
    return message if len(message) <= MAX_MESSAGE else message[: MAX_MESSAGE - 1] + "…"


class ConnectionInactiveError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "connection_inactive"

    def __init__(self) -> None:
        super().__init__("La conexión está desactivada")


class RestSourceError(AppError):
    """La operación solo tiene sentido en una BBDD (explorador, asistente de SQL)."""

    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "rest_source"

    def __init__(self) -> None:
        super().__init__("Una fuente REST no tiene esquema ni admite SQL")
