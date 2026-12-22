"""Errores de autenticación (se traducen a respuestas con el formato común)."""

from __future__ import annotations

from http import HTTPStatus

from cuadro_mando.api.errors import AppError


class AuthError(AppError):
    status_code = HTTPStatus.UNAUTHORIZED
    code = "unauthorized"


class InvalidCredentialsError(AuthError):
    code = "invalid_credentials"

    def __init__(self) -> None:
        super().__init__("Usuario o contraseña incorrectos")


class AccountLockedError(AuthError):
    code = "account_locked"

    def __init__(self) -> None:
        super().__init__(
            "Cuenta bloqueada temporalmente por demasiados intentos fallidos. "
            "Inténtalo de nuevo más tarde o contacta con un administrador."
        )


class NotAuthenticatedError(AuthError):
    code = "not_authenticated"

    def __init__(self) -> None:
        super().__init__("Es necesario iniciar sesión")


class InvalidTokenError(AuthError):
    code = "invalid_token"

    def __init__(self) -> None:
        super().__init__("Token de API no válido, revocado o caducado")


class InsufficientScopeError(AppError):
    status_code = HTTPStatus.FORBIDDEN
    code = "insufficient_scope"

    def __init__(self, scope: str) -> None:
        super().__init__(f"El token no tiene el ámbito «{scope}»", detail={"scope": scope})


class CsrfError(AppError):
    status_code = HTTPStatus.FORBIDDEN
    code = "csrf_failed"

    def __init__(self) -> None:
        super().__init__("Falta el token CSRF o no es válido; recarga la página")


class PasswordChangeRequiredError(AppError):
    status_code = HTTPStatus.FORBIDDEN
    code = "password_change_required"

    def __init__(self) -> None:
        super().__init__("Debes cambiar la contraseña antes de continuar")


class PasswordPolicyError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "password_policy"

    def __init__(self, problems: list[str]) -> None:
        super().__init__("La contraseña no cumple la política", detail=problems)
