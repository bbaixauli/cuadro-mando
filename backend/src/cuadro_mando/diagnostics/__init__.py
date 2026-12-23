"""Diagnóstico por pasos de las integraciones externas (BBDD, LDAP, LLM…).

Cada prueba recorre pasos en orden (DNS, TCP, TLS, protocolo, autenticación, uso) y se detiene
en el primero que falla: los siguientes quedan omitidos. Cada paso guarda el mensaje original y,
si se reconoce el error, una pista de qué revisar (``catalog``).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from cuadro_mando.connectors.errors import describe
from cuadro_mando.diagnostics.catalog import Kind, explain


class StepStatus(StrEnum):
    OK = "ok"
    WARNING = "warning"
    """Correcto, pero con algo que conviene revisar."""
    FAILED = "failed"
    SKIPPED = "skipped"
    """No se ha llegado a ejecutar porque falló un paso anterior."""


@dataclass(slots=True)
class Step:
    key: str
    title: str
    status: StepStatus
    message: str = ""
    hint: str | None = None
    code: str | None = None
    """Error reconocido del catálogo (p. ej. ``ORA-01017``)."""
    duration_ms: int = 0
    detail: dict[str, Any] = field(default_factory=dict)


class StepFailed(Exception):  # noqa: N818 (se lanza dentro de un paso para fallarlo)
    """Falla el paso con un mensaje y una pista propios."""

    def __init__(
        self,
        message: str,
        hint: str | None = None,
        *,
        code: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.code = code
        self.detail = detail or {}


@dataclass(slots=True)
class Done:
    """Resultado de un paso correcto. Con ``warning`` el paso queda como aviso."""

    message: str
    value: Any = None
    warning: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Diagnosis:
    kind: Kind
    """Tipo de integración, para interpretar los errores (``catalog``)."""
    steps: list[Step] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(s.status != StepStatus.FAILED for s in self.steps)

    @property
    def stopped(self) -> bool:
        return any(s.status == StepStatus.FAILED for s in self.steps)

    @property
    def failure(self) -> Step | None:
        return next((s for s in self.steps if s.status == StepStatus.FAILED), None)

    @property
    def duration_ms(self) -> int:
        return sum(s.duration_ms for s in self.steps)

    def run(self, key: str, title: str, check: Callable[[], Done]) -> Any:
        """Ejecuta un paso; devuelve ``Done.value`` o ``None`` si falla o se omite."""
        if self.stopped:
            self.steps.append(Step(key, title, StepStatus.SKIPPED))
            return None
        start = time.perf_counter()
        try:
            done = check()
        except StepFailed as exc:
            step = Step(key, title, StepStatus.FAILED, exc.message, exc.hint, exc.code)
            step.detail = exc.detail
        except Exception as exc:
            message = describe(exc)
            found = explain(message, self.kind)
            step = Step(
                key,
                title,
                StepStatus.FAILED,
                message,
                found.hint if found else None,
                found.code if found else None,
            )
        else:
            step = Step(
                key,
                title,
                StepStatus.WARNING if done.warning else StepStatus.OK,
                done.message,
                done.warning,
                detail=done.detail,
            )
            step.duration_ms = round((time.perf_counter() - start) * 1000)
            self.steps.append(step)
            return done.value
        step.duration_ms = round((time.perf_counter() - start) * 1000)
        self.steps.append(step)
        return None

    def skip(self, key: str, title: str, message: str) -> None:
        """Paso que no aplica (p. ej. TLS desactivado): se muestra como omitido con el motivo."""
        self.steps.append(Step(key, title, StepStatus.SKIPPED, message))
