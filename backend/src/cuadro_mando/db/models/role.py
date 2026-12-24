"""Roles, permisos globales, asignaciones a usuarios y permisos por objeto."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Column, ForeignKey, Index, String, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cuadro_mando.db.base import Base, IdMixin, TimestampMixin

# Importa app_user antes de definir user_role: la convención de nombres de las claves foráneas
# necesita que la tabla referenciada exista ya en los metadatos.
from cuadro_mando.db.models import user as _user  # noqa: F401

if TYPE_CHECKING:
    from cuadro_mando.db.models.user import User


class Role(IdMixin, TimestampMixin, Base):
    __tablename__ = "app_role"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(String(500))

    permission_rows: Mapped[list[RolePermission]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, lazy="selectin"
    )
    users: Mapped[list[User]] = relationship(secondary="user_role", back_populates="roles")
    grants: Mapped[list[ObjectGrant]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )
    ldap_group_rows: Mapped[list[RoleLdapGroup]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, lazy="selectin"
    )

    @property
    def ldap_groups(self) -> list[str]:
        return sorted(row.group_name for row in self.ldap_group_rows)

    @ldap_groups.setter
    def ldap_groups(self, values: list[str]) -> None:
        current = {row.group_name: row for row in self.ldap_group_rows}
        wanted = {v.strip() for v in values if v.strip()}
        self.ldap_group_rows = [current.get(g) or RoleLdapGroup(group_name=g) for g in wanted]

    @property
    def permissions(self) -> set[str]:
        return {row.permission for row in self.permission_rows}

    @permissions.setter
    def permissions(self, values: set[str]) -> None:
        current = {row.permission: row for row in self.permission_rows}
        self.permission_rows = [current.get(p) or RolePermission(permission=p) for p in values]


# Tras app_role, por el mismo motivo.
user_role = Table(
    "user_role",
    Base.metadata,
    Column("user_id", BigInteger, ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", BigInteger, ForeignKey("app_role.id", ondelete="CASCADE"), primary_key=True),
    Index(None, "role_id"),
)


class RolePermission(Base):
    """Permiso global (ver ``cuadro_mando.auth.permissions.Permission``) de un rol."""

    __tablename__ = "role_permission"

    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_role.id", ondelete="CASCADE"), primary_key=True
    )
    permission: Mapped[str] = mapped_column(String(50), primary_key=True)


class RoleLdapGroup(Base):
    """Grupo LDAP (DN o nombre) cuyos miembros reciben el rol al iniciar sesión."""

    __tablename__ = "role_ldap_group"

    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_role.id", ondelete="CASCADE"), primary_key=True
    )
    group_name: Mapped[str] = mapped_column(String(500), primary_key=True)


class ObjectGrant(Base):
    """Permiso de un rol sobre un objeto concreto (consulta, dataset, cuadro de mando…).

    Sin clave foránea al objeto porque apunta a tablas distintas según ``object_type``: al borrar un
    objeto hay que borrar sus permisos (y sus favoritos) con
    ``cuadro_mando.auth.authz.delete_object_grants``.
    """

    __tablename__ = "object_grant"
    __table_args__ = (Index(None, "object_type", "object_id"),)

    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_role.id", ondelete="CASCADE"), primary_key=True
    )
    object_type: Mapped[str] = mapped_column(String(30), primary_key=True)
    object_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    permission: Mapped[str] = mapped_column(String(20), primary_key=True)
