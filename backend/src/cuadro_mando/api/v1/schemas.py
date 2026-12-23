"""Modelos de entrada/salida compartidos por los endpoints v1."""

from __future__ import annotations

import datetime as dt
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from cuadro_mando.auth.service import is_locked
from cuadro_mando.db.models import User
from cuadro_mando.db.types import utcnow
from cuadro_mando.diagnostics import Step, StepStatus


class RoleRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    display_name: str
    email: str | None
    auth_source: str
    is_active: bool
    is_superuser: bool
    must_change_password: bool
    locked: bool
    last_login_at: dt.datetime | None
    created_at: dt.datetime
    roles: list[RoleRef]
    attributes: dict[str, list[str]] | None = None
    """Atributos sincronizados del directorio (usuarios LDAP)."""
    synced_at: dt.datetime | None = None

    @classmethod
    def of(cls, user: User) -> UserOut:
        computed = {"locked", "roles"}
        return cls.model_validate(
            {
                **{k: getattr(user, k) for k in cls.model_fields if k not in computed},
                "locked": is_locked(user, utcnow()),
                "roles": [
                    RoleRef.model_validate(r) for r in sorted(user.roles, key=lambda r: r.name)
                ],
            }
        )


class Page[T](BaseModel):
    items: list[T]
    total: int
    offset: int
    limit: int


Username = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._@-]+$")
DisplayName = Field(min_length=1, max_length=200)
Password = Field(min_length=1, max_length=256)

__all__ = ["DisplayName", "EmailStr", "Page", "Password", "RoleRef", "UserOut", "Username"]


class StepOut(BaseModel):
    """Paso de un diagnóstico (DNS, TCP, TLS, servidor, autenticación…)."""

    key: str
    title: str
    status: StepStatus
    message: str
    hint: str | None = Field(description="Causa probable y qué revisar, si se reconoce.")
    code: str | None = Field(description="Error reconocido (p. ej. ORA-01017, TLS-CA).")
    duration_ms: int
    detail: dict[str, Any] = Field(description="Datos del paso (p. ej. el certificado TLS).")

    @classmethod
    def of(cls, step: Step) -> StepOut:
        return cls(
            key=step.key,
            title=step.title,
            status=step.status,
            message=step.message,
            hint=step.hint,
            code=step.code,
            duration_ms=step.duration_ms,
            detail=step.detail,
        )
