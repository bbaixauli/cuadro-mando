"""Diagnóstico de LDAP / Active Directory desde la administración."""

from __future__ import annotations

from typing import Annotated, Any

import structlog
from fastapi import APIRouter
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.v1.schemas import StepOut
from cuadro_mando.audit import AuditAction, AuditDep, AuditResult
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.config import LdapSettings
from cuadro_mando.db.models import Role, RoleLdapGroup, User
from cuadro_mando.diagnostics import Done, StepStatus
from cuadro_mando.diagnostics.ldap import diagnose_ldap

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/ldap", tags=["ldap"])

LdapAdmin = Annotated[
    Principal, require(Permission.USERS_MANAGE, Permission.ROLES_MANAGE, any_of=True)
]


class LdapTest(BaseModel):
    username: str | None = Field(
        default=None,
        max_length=100,
        description="Usuario que buscar en el directorio (opcional).",
    )
    password: SecretStr | None = Field(
        default=None,
        description="Contraseña del usuario (opcional): sin ella no se comprueba. No se guarda.",
    )


class LdapTestUser(BaseModel):
    dn: str
    display_name: str
    email: str | None
    attributes: dict[str, list[str]]
    groups: list[str] = Field(description="Nombres de los grupos (con anidados).")
    roles: list[str] = Field(description="Roles que recibiría por sus grupos.")
    exists: bool = Field(description="Ya tiene usuario en la aplicación.")


class LdapTestResult(BaseModel):
    ok: bool
    duration_ms: int
    steps: list[StepOut]
    user: LdapTestUser | None


def _mapped_roles(db: Session) -> list[Role]:
    return list(
        db.scalars(select(Role).where(Role.id.in_(select(RoleLdapGroup.role_id).distinct()))).all()
    )


def _role_groups(roles: list[Role]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for role in roles:
        for group in role.ldap_groups:
            groups.setdefault(group, []).append(role.name)
    return groups


def run_ldap_test(
    db: Session, settings: LdapSettings, username: str | None, password: str | None
) -> LdapTestResult:
    """Diagnóstico con ``settings`` (la configuración vigente o un borrador sin guardar)."""
    roles = _mapped_roles(db)
    result = diagnose_ldap(settings, username, password, role_groups=_role_groups(roles))
    diagnosis = result.diagnosis
    user_out = None
    if result.user is not None:
        ldap_user = result.user
        granted = sorted(r.name for r in roles if any(ldap_user.in_group(g) for g in r.ldap_groups))
        diagnosis.run(
            "roles",
            "Roles",
            lambda: Done(
                f"Recibiría: {', '.join(granted)}.",
                warning=None
                if granted
                else "Ningún rol tiene asignado alguno de sus grupos: entraría sin permisos "
                "salvo los roles asignados a mano.",
            ),
        )
        user_out = LdapTestUser(
            dn=ldap_user.dn,
            display_name=ldap_user.display_name,
            email=ldap_user.email,
            attributes=ldap_user.attributes,
            groups=sorted(g.name for g in ldap_user.groups),
            roles=granted,
            exists=db.scalar(select(User.id).where(User.username == ldap_user.username))
            is not None,
        )
    return LdapTestResult(
        ok=diagnosis.ok,
        duration_ms=diagnosis.duration_ms,
        steps=[StepOut.of(s) for s in diagnosis.steps],
        user=user_out,
    )


def normalized(body: LdapTest) -> tuple[str | None, str | None]:
    username = body.username.strip().lower() if body.username and body.username.strip() else None
    password = body.password.get_secret_value() if body.password else None
    return username, password or None


def audit_ldap_test(
    audit: AuditDep, actor: Principal, result: LdapTestResult, username: str | None, **extra: Any
) -> None:
    failed = next((s for s in result.steps if s.status == StepStatus.FAILED), None)
    detail: dict[str, Any] = {"username": username, **extra}
    if failed:
        detail |= {"step": failed.key, "error": failed.message}
    audit(
        AuditAction.LDAP_TEST,
        actor.user,
        result=AuditResult.SUCCESS if result.ok else AuditResult.FAILURE,
        detail=detail,
    )
    log.info("ldap_probado", ok=result.ok, paso_fallido=failed.key if failed else None, **extra)


@router.post(
    "/test",
    response_model=LdapTestResult,
    summary="Probar LDAP",
    description=(
        "Revisa por pasos la configuración LDAP (``CM_LDAP__*``): servidores (DNS, TCP, TLS, "
        "LDAP), cuenta de servicio, bases y filtros de búsqueda, grupos de los roles y, con un "
        "usuario, su DN, contraseña, grupos, grupo requerido y los roles que recibiría. Cada "
        "paso trae, si falla, una pista de qué revisar. No inicia sesión ni crea el usuario. "
        "Queda auditado (sin la contraseña)."
    ),
)
def test_ldap(
    body: LdapTest, db: SessionDep, settings: SettingsDep, actor: LdapAdmin, audit: AuditDep
) -> LdapTestResult:
    username, password = normalized(body)
    result = run_ldap_test(db, settings.ldap, username, password)
    audit_ldap_test(audit, actor, result, username)
    return result
