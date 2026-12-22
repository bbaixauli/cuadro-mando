"""Errores de las fuentes de datos expuestos por la API."""

from __future__ import annotations

from http import HTTPStatus

from cuadro_mando.api.errors import AppError


class SourceError(AppError):
    """La BBDD de origen ha devuelto un error o no responde (502)."""

    status_code = HTTPStatus.BAD_GATEWAY
    code = "source_error"

    def __init__(self, exc: BaseException) -> None:
        message = (str(exc).strip() or type(exc).__name__).splitlines()[0][:500]
        super().__init__(f"Error de la base de datos de origen: {message}")


class ConnectionInactiveError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "connection_inactive"

    def __init__(self) -> None:
        super().__init__("La conexión está desactivada")
