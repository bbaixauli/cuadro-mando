from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from cuadro_mando.auth.permissions import (
    ALL_PERMISSIONS,
    ObjectPermission,
    Permission,
    Principal,
    can_access,
    expand,
    global_permissions,
)

pytestmark = pytest.mark.unit

V, E, X, D = (
    ObjectPermission.VIEW,
    ObjectPermission.EDIT,
    ObjectPermission.EXECUTE,
    ObjectPermission.DOWNLOAD,
)


def _user(*roles: set[str], superuser: bool = False, user_id: int = 1) -> Any:
    return SimpleNamespace(
        id=user_id,
        username="ana",
        is_superuser=superuser,
        roles=[SimpleNamespace(id=i, permissions=p) for i, p in enumerate(roles, 1)],
    )


@pytest.mark.parametrize(
    ("granted", "expected"),
    [
        ([], set()),
        (["view"], {V}),
        (["execute"], {V, X}),
        (["download"], {V, D}),
        (["edit"], {V, E, X, D}),
        (["view", "desconocido"], {V}),
    ],
)
def test_expand_aplica_implicaciones(granted: list[str], expected: set[ObjectPermission]) -> None:
    assert expand(granted) == expected


def test_global_permissions_ignora_los_retirados() -> None:
    assert global_permissions(["users.manage", "antiguo.permiso"]) == {Permission.USERS_MANAGE}


def test_principal_une_los_permisos_de_sus_roles() -> None:
    principal = Principal.of(_user({"users.manage"}, {"audit.view", "users.manage"}))

    assert principal.permissions == {Permission.USERS_MANAGE, Permission.AUDIT_VIEW}
    assert principal.role_ids == {1, 2}
    assert principal.has(Permission.USERS_MANAGE)
    assert principal.has(Permission.USERS_MANAGE, Permission.AUDIT_VIEW)
    assert not principal.has(Permission.USERS_MANAGE, Permission.ROLES_MANAGE)
    assert principal.has_any(Permission.ROLES_MANAGE, Permission.AUDIT_VIEW)
    assert not principal.has_any(Permission.ROLES_MANAGE)


def test_sin_roles_no_tiene_permisos() -> None:
    principal = Principal.of(_user())

    assert principal.permissions == frozenset()
    assert not principal.has_any(*Permission)


def test_superusuario_lo_tiene_todo() -> None:
    principal = Principal.of(_user(superuser=True))

    assert principal.permissions == ALL_PERMISSIONS
    assert principal.has(*Permission)
    assert principal.can_grant(Permission)
    assert can_access(principal, [], ObjectPermission.EDIT)


def test_solo_concede_lo_que_tiene() -> None:
    principal = Principal.of(_user({"users.manage", "audit.view"}))

    assert principal.can_grant([])
    assert principal.can_grant(["audit.view"])
    assert not principal.can_grant(["audit.view", "roles.manage"])


@pytest.mark.parametrize(
    ("granted", "wanted", "allowed"),
    [
        ([], V, False),
        (["view"], V, True),
        (["view"], D, False),
        (["download"], V, True),
        (["edit"], D, True),
        (["execute"], E, False),
    ],
)
def test_can_access(granted: list[str], wanted: ObjectPermission, allowed: bool) -> None:
    assert can_access(Principal.of(_user()), granted, wanted) is allowed


def test_el_propietario_puede_todo() -> None:
    principal = Principal.of(_user(user_id=7))

    assert can_access(principal, [], E, owner_id=7)
    assert not can_access(principal, [], E, owner_id=8)
