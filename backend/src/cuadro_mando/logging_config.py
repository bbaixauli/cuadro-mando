"""Logging estructurado con structlog sobre el logging estándar.

Todos los logs (aplicación, uvicorn, SQLAlchemy, alembic…) salen por el mismo formateador: JSON en
producción o legible en consola en desarrollo. El contexto ligado con ``structlog.contextvars``
(p. ej. ``request_id``) se añade a cada línea.
"""

from __future__ import annotations

import logging
import logging.config
from typing import Any

import structlog

from cuadro_mando.config import LogFormat, Settings


def _drop_color_message(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """Uvicorn añade ``color_message`` (con códigos ANSI) a sus logs; no aporta nada."""
    event_dict.pop("color_message", None)
    return event_dict


_SHARED_PROCESSORS: list[Any] = [
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.add_log_level,
    structlog.stdlib.add_logger_name,
    structlog.processors.TimeStamper(fmt="iso", utc=True),
    structlog.stdlib.ExtraAdder(),
    _drop_color_message,
]


def configure_logging(settings: Settings) -> None:
    renderer: Any
    if settings.log_format is LogFormat.JSON:
        renderer = structlog.processors.JSONRenderer()
        exc_processors: list[Any] = [structlog.processors.dict_tracebacks]
    else:
        renderer = structlog.dev.ConsoleRenderer()
        exc_processors = []

    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "structlog": {
                    "()": structlog.stdlib.ProcessorFormatter,
                    "foreign_pre_chain": _SHARED_PROCESSORS,
                    "processors": [
                        structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                        *exc_processors,
                        renderer,
                    ],
                }
            },
            "handlers": {
                "default": {"class": "logging.StreamHandler", "formatter": "structlog"},
            },
            "root": {"handlers": ["default"], "level": settings.log_level.upper()},
            "loggers": {
                # Las peticiones las registra RequestContextMiddleware con más contexto.
                "uvicorn.access": {"level": "WARNING"},
                # Cada petición al LLM ya queda auditada; no se registra también la URL.
                "httpx2": {"level": "WARNING"},
                "uvicorn.error": {"level": settings.log_level.upper()},
            },
        }
    )
    structlog.configure(
        processors=[
            *_SHARED_PROCESSORS,
            structlog.processors.StackInfoRenderer(),
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
