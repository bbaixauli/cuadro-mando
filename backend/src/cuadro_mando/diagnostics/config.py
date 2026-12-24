"""Revisión de la configuración sin conectar a nada: se registra en los logs al arrancar.

Avisa de lo que suele acabar en un error difícil de entender más tarde (una CA que no está
montada, una URL del LLM con ``/v1`` de más, contraseñas que viajan sin cifrar…). Lo que necesita
red (servidores, credenciales) queda para el estado del sistema y ``cuadro-mando-diag``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

import structlog

from cuadro_mando.config import Environment, Settings
from cuadro_mando.crypto import SecretBox
from cuadro_mando.diagnostics import Done, StepFailed
from cuadro_mando.diagnostics.ldap import check_config as check_ldap
from cuadro_mando.diagnostics.llm import check_config as check_llm
from cuadro_mando.runtime_settings import Stored, ignored_env

log = structlog.get_logger(__name__)


class Level(StrEnum):
    WARNING = "warning"
    ERROR = "error"
    """La función afectada no va a funcionar."""


@dataclass(frozen=True, slots=True)
class ConfigIssue:
    area: str
    level: Level
    message: str
    hint: str | None = None


def config_issues(
    settings: Settings,
    *,
    env: Settings | None = None,
    stored: Stored | None = None,
    box: SecretBox | None = None,
) -> list[ConfigIssue]:
    """Problemas de ``settings`` (la configuración efectiva).

    Con ``stored`` (la configuración de la administración) y ``env`` (la del entorno), avisa
    también de las variables del entorno que se ignoran porque manda la administración.
    """
    issues: list[ConfigIssue] = [
        ConfigIssue(
            "settings",
            Level.WARNING,
            f"{ignored.variable} está en el entorno, pero manda el valor de la administración.",
            "Cámbialo en Administración → Configuración y quita la variable del entorno.",
        )
        for ignored in ignored_env(env or settings, stored or {}, box)
    ]
    integrations: list[tuple[str, bool, Callable[[], Done]]] = [
        ("ldap", settings.ldap.enabled, lambda: check_ldap(settings.ldap)),
        ("llm", settings.llm.enabled, lambda: check_llm(settings.llm)),
    ]
    for area, enabled, check in integrations:
        if not enabled:
            continue
        try:
            done = check()
        except StepFailed as exc:
            issues.append(ConfigIssue(area, Level.ERROR, exc.message, exc.hint))
        else:
            if done.warning:
                issues.append(ConfigIssue(area, Level.WARNING, done.warning))
    secrets = settings.secrets
    if secrets.master_key is None and secrets.master_key_file is None:
        issues.append(
            ConfigIssue(
                "secrets",
                Level.WARNING,
                "Sin clave maestra: no se pueden guardar credenciales de fuentes de datos.",
                "Define CM_SECRETS__MASTER_KEY (openssl rand -base64 32).",
            )
        )
    elif secrets.master_key_file is not None and not secrets.master_key_file.is_file():
        issues.append(
            ConfigIssue(
                "secrets",
                Level.ERROR,
                f"No existe el fichero de la clave maestra «{secrets.master_key_file}».",
                "Revisa CM_SECRETS__MASTER_KEY_FILE: es una ruta dentro del contenedor.",
            )
        )
    production = settings.environment == Environment.PRODUCTION
    if production and settings.auth.cookie_secure is False:
        issues.append(
            ConfigIssue(
                "auth",
                Level.WARNING,
                "Cookies de sesión sin Secure en producción (CM_AUTH__COOKIE_SECURE=false).",
                "Solo tiene sentido sin HTTPS; la sesión puede viajar sin cifrar.",
            )
        )
    return issues


def log_config_issues(
    settings: Settings,
    *,
    env: Settings | None = None,
    stored: Stored | None = None,
    box: SecretBox | None = None,
) -> list[ConfigIssue]:
    """Registra cada problema de configuración (al arrancar) y los devuelve."""
    issues = config_issues(settings, env=env, stored=stored, box=box)
    for issue in issues:
        emit = log.error if issue.level == Level.ERROR else log.warning
        emit("configuracion_revisable", area=issue.area, aviso=issue.message, pista=issue.hint)
    return issues
