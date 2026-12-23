"""Modelos de entrada/salida compartidos por los endpoints v1."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from cuadro_mando.auth.service import is_locked
from cuadro_mando.db.models import User
from cuadro_mando.db.types import utcnow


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
