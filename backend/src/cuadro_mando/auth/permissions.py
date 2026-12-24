"""Catálogo de permisos y evaluador (sin acceso a la BBDD).

Hay dos tipos de permisos, que se conceden siempre a roles:

- **Globales** (``Permission``): funciones de la aplicación, como administrar usuarios.
- **Por objeto** (``ObjectPermission``): ver, editar, ejecutar o descargar un objeto concreto
  (``ObjectType``). Algunos implican otros (ver ``OBJECT_IMPLIES``).

Los superusuarios tienen todos los permisos. Regla contra la escalada de privilegios: quien no es
superusuario solo puede conceder permisos que él mismo tiene.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cuadro_mando.db.models import User


class Permission(StrEnum):
    USERS_MANAGE = "users.manage"
    """Crear y modificar usuarios y asignarles roles."""
    ROLES_MANAGE = "roles.manage"
    """Crear y modificar roles y sus permisos."""
    CONNECTIONS_MANAGE = "connections.manage"
    """Gestionar servidores, credenciales y conexiones a BBDD."""
    QUERIES_CREATE = "queries.create"
    """Crear consultas nuevas."""
    DASHBOARDS_CREATE = "dashboards.create"
    """Crear cuadros de mando nuevos."""
    TABLES_MANAGE = "tables.manage"
    """Crear y modificar tablas internas."""
    AUDIT_VIEW = "audit.view"
    """Consultar la auditoría y el uso."""
    APPEARANCE_MANAGE = "appearance.manage"
    """Configurar la apariencia: colores, logos, tipografía, pie y aviso de acceso."""
    SETTINGS_MANAGE = "settings.manage"
    """Configurar la aplicación: políticas, límites, LDAP y LLM (Administración → Configuración)."""
    DELIVERIES_MANAGE = "deliveries.manage"
    """Enviar los resultados de las consultas planificadas a otros sistemas (correo, carpetas…)."""
    SYSTEM_STATUS = "system.status"
    """Ver en la página de inicio el estado de la BBDD interna, Redis, workers y planificador."""


class ObjectType(StrEnum):
    QUERY = "query"
    DATASET = "dataset"
    DASHBOARD = "dashboard"
    TABLE = "table"


class ObjectPermission(StrEnum):
    VIEW = "view"
    EDIT = "edit"
    EXECUTE = "execute"
    DOWNLOAD = "download"


OBJECT_IMPLIES: dict[ObjectPermission, frozenset[ObjectPermission]] = {
    ObjectPermission.EDIT: frozenset(
        {ObjectPermission.VIEW, ObjectPermission.EXECUTE, ObjectPermission.DOWNLOAD}
    ),
    ObjectPermission.EXECUTE: frozenset({ObjectPermission.VIEW}),
    ObjectPermission.DOWNLOAD: frozenset({ObjectPermission.VIEW}),
}

ALL_PERMISSIONS = frozenset(Permission)
ALL_OBJECT_PERMISSIONS = frozenset(ObjectPermission)


def expand(permissions: Iterable[str]) -> frozenset[ObjectPermission]:
    """Permisos por objeto efectivos: los concedidos y los que implican (ignora desconocidos)."""
    result: set[ObjectPermission] = set()
    for value in permissions:
        if value in ALL_OBJECT_PERMISSIONS:
            perm = ObjectPermission(value)
            result.add(perm)
            result |= OBJECT_IMPLIES.get(perm, frozenset())
    return frozenset(result)


def global_permissions(permissions: Iterable[str]) -> frozenset[Permission]:
    """Solo los permisos globales conocidos (los retirados del catálogo se ignoran)."""
    return frozenset(Permission(p) for p in permissions if p in ALL_PERMISSIONS)


@dataclass(frozen=True, eq=False)
class Principal:
    """Usuario autenticado con sus permisos globales efectivos ya calculados."""

    user: User
    permissions: frozenset[Permission]
    role_ids: frozenset[int] = field(default_factory=frozenset)
    token_scopes: frozenset[str] | None = None
    """Ámbitos del token de API con el que se autentica; ``None`` con sesión web."""
    impersonator: User | None = None
    """Administrador que está viendo la aplicación como ``user`` («ver como usuario»)."""

    @classmethod
    def of(
        cls,
        user: User,
        *,
        token_scopes: frozenset[str] | None = None,
        impersonator: User | None = None,
    ) -> Principal:
        role_ids = frozenset(r.id for r in user.roles)
        if user.is_superuser:
            return cls(user, ALL_PERMISSIONS, role_ids, token_scopes, impersonator)
        perms = global_permissions(p for role in user.roles for p in role.permissions)
        return cls(user, perms, role_ids, token_scopes, impersonator)

    @property
    def via_token(self) -> bool:
        return self.token_scopes is not None

    @property
    def is_superuser(self) -> bool:
        return self.user.is_superuser

    @property
    def username(self) -> str:
        return self.user.username

    def has(self, *permissions: Permission) -> bool:
        """Tiene todos los permisos indicados."""
        return self.is_superuser or all(p in self.permissions for p in permissions)

    def has_any(self, *permissions: Permission) -> bool:
        return self.is_superuser or any(p in self.permissions for p in permissions)

    def can_grant(self, permissions: Iterable[str]) -> bool:
        """Puede conceder estos permisos globales (los tiene todos)."""
        return self.is_superuser or set(permissions) <= self.permissions


def can_access(
    principal: Principal,
    granted: Iterable[str],
    wanted: ObjectPermission,
    *,
    owner_id: int | None = None,
) -> bool:
    """Decide el acceso a un objeto a partir de los permisos concedidos a los roles del usuario.

    El superusuario y el propietario del objeto (si lo tiene) pueden todo.
    """
    if principal.is_superuser or (owner_id is not None and owner_id == principal.user.id):
        return True
    return wanted in expand(granted)
