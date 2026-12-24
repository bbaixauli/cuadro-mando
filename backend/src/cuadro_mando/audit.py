"""Servicio de auditoría: registra eventos en ``audit_event``.

Los eventos se añaden a la sesión de la petición, de modo que quedan en la misma transacción que
el cambio que describen: si el cambio se deshace, el evento también.
"""

from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Any, cast

from fastapi import Depends, Request
from sqlalchemy import delete
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep
from cuadro_mando.db.models import AuditEvent, User
from cuadro_mando.db.types import utcnow

if TYPE_CHECKING:
    from sqlalchemy.engine import CursorResult

_USER_AGENT_MAX = 400


class AuditAction(StrEnum):
    LOGIN = "auth.login"
    LOGOUT = "auth.logout"
    PASSWORD_CHANGE = "auth.password_change"
    USER_CREATE = "user.create"
    USER_UPDATE = "user.update"
    USER_PASSWORD_RESET = "user.password_reset"
    USER_UNLOCK = "user.unlock"
    VIEW_AS = "security.view_as"
    SERVICE_ACCOUNT_CREATE = "user.service_account_create"
    ROLE_CREATE = "role.create"
    ROLE_UPDATE = "role.update"
    ROLE_DELETE = "role.delete"
    ROLE_OBJECT_GRANT = "role.object_grant"
    TOKEN_CREATE = "token.create"
    TOKEN_REVOKE = "token.revoke"
    DB_SERVER_CREATE = "db_server.create"
    DB_SERVER_UPDATE = "db_server.update"
    DB_SERVER_TEST = "db_server.test"
    DB_SERVER_DELETE = "db_server.delete"
    DB_CREDENTIAL_CREATE = "db_credential.create"
    DB_CREDENTIAL_UPDATE = "db_credential.update"
    DB_CREDENTIAL_DELETE = "db_credential.delete"
    CONNECTION_CREATE = "connection.create"
    CONNECTION_UPDATE = "connection.update"
    CONNECTION_DELETE = "connection.delete"
    CONNECTION_TEST = "connection.test"
    QUERY_CREATE = "query.create"
    QUERY_UPDATE = "query.update"
    QUERY_DELETE = "query.delete"
    QUERY_RESTORE = "query.restore"
    """Restauración de una versión anterior de la definición."""
    QUERY_PREVIEW = "query.preview"
    QUERY_RUN = "query.run"
    DATASET_DOWNLOAD = "dataset.download"
    DATASET_EXPORT = "dataset.export"
    DATASET_SECURITY = "dataset.security"
    DATASET_CREATE = "dataset.create"
    """Creación de un dataset combinado."""
    DATASET_UPDATE = "dataset.update"
    DATASET_DELETE = "dataset.delete"
    QUERY_CANCEL = "query.cancel"
    QUERY_SCHEDULE = "query.schedule"
    TABLE_CREATE = "table.create"
    TABLE_UPDATE = "table.update"
    TABLE_DELETE = "table.delete"
    TABLE_ROWS = "table.rows"
    TABLE_IMPORT = "table.import"
    DASHBOARD_CREATE = "dashboard.create"
    DASHBOARD_UPDATE = "dashboard.update"
    DASHBOARD_DELETE = "dashboard.delete"
    DASHBOARD_PUBLISH = "dashboard.publish"
    DASHBOARD_UNPUBLISH = "dashboard.unpublish"
    DASHBOARD_VIEW = "dashboard.view"
    DASHBOARD_EXPORT = "dashboard.export"
    OBJECT_SHARE = "object.share"
    QUERY_EXECUTE = "query.execute"
    """Ejecución de una consulta en un worker (planificada o bajo demanda), con su resultado."""
    API_CALL = "api.call"
    """Llamada a la API con un token (integraciones)."""
    AUDIT_EXPORT = "audit.export"
    AUDIT_PURGE = "audit.purge"
    LLM_REQUEST = "llm.request"
    LDAP_TEST = "ldap.test"
    APPEARANCE_UPDATE = "appearance.update"
    APPEARANCE_RESET = "appearance.reset"
    APPEARANCE_IMPORT = "appearance.import"
    APPEARANCE_IMAGE_UPDATE = "appearance.image_update"
    APPEARANCE_IMAGE_DELETE = "appearance.image_delete"
    SETTINGS_UPDATE = "settings.update"
    SETTINGS_RESET = "settings.reset"
    SETTINGS_SEED = "settings.seed"
    SETTINGS_TEST = "settings.test"
    DELIVERY_CREATE = "delivery.create"
    DELIVERY_UPDATE = "delivery.update"
    DELIVERY_DELETE = "delivery.delete"
    DELIVERY_SEND = "delivery.send"
    DELIVERY_RESEND = "delivery.resend"
    DELIVERY_DOWNLOAD = "delivery.download"
    DELIVERY_LINK_REVOKE = "delivery.link_revoke"
    DELIVERY_TARGET_CREATE = "delivery_target.create"
    DELIVERY_TARGET_UPDATE = "delivery_target.update"
    DELIVERY_TARGET_TEST = "delivery_target.test"
    DELIVERY_TARGET_DELETE = "delivery_target.delete"


class AuditResult(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"
    """La operación no se completó (credenciales incorrectas, servicio caído…)."""
    DENIED = "denied"
    """Falta de permisos."""


class AuditObjectType(StrEnum):
    USER = "user"
    ROLE = "role"
    TOKEN = "token"
    DB_SERVER = "db_server"
    DB_CREDENTIAL = "db_credential"
    CONNECTION = "connection"
    QUERY = "query"
    DATASET = "dataset"
    DASHBOARD = "dashboard"
    TABLE = "table"
    DELIVERY = "delivery"
    DELIVERY_TARGET = "delivery_target"


@dataclass(frozen=True, slots=True)
class AuditContext:
    """Datos de la petición que se guardan con cada evento."""

    client_ip: str | None = None
    user_agent: str | None = None
    request_id: str | None = None
    started_at: float | None = None
    """``time.perf_counter()`` al empezar la petición, para calcular la duración."""

    @classmethod
    def of(cls, request: Request) -> AuditContext:
        user_agent = request.headers.get("user-agent")
        return cls(
            client_ip=request.client.host if request.client else None,
            user_agent=user_agent[:_USER_AGENT_MAX] if user_agent else None,
            request_id=getattr(request.state, "request_id", None),
            started_at=getattr(request.state, "started_at", None),
        )


def record(
    db: Session,
    action: AuditAction,
    context: AuditContext,
    *,
    user: User | None = None,
    username: str | None = None,
    result: AuditResult = AuditResult.SUCCESS,
    object_type: AuditObjectType | None = None,
    object_id: int | str | None = None,
    object_name: str | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditEvent:
    """Añade un evento a la sesión (lo guarda el commit de quien llama)."""
    duration_ms = (
        round((time.perf_counter() - context.started_at) * 1000)
        if context.started_at is not None
        else None
    )
    audit_event = AuditEvent(
        user_id=user.id if user else None,
        username=user.username if user else username,
        action=action,
        result=result,
        object_type=object_type,
        object_id=str(object_id) if object_id is not None else None,
        object_name=object_name[:200] if object_name else None,
        client_ip=context.client_ip,
        user_agent=context.user_agent,
        request_id=context.request_id,
        duration_ms=duration_ms,
        detail=detail or None,
    )
    db.add(audit_event)
    return audit_event


class Auditor:
    """Dependencia que registra eventos en la sesión de la petición con su contexto."""

    def __init__(self, db: Session, context: AuditContext) -> None:
        self.db = db
        self.context = context

    def __call__(
        self,
        action: AuditAction,
        user: User | None,
        *,
        result: AuditResult = AuditResult.SUCCESS,
        object_type: AuditObjectType | None = None,
        object_id: int | str | None = None,
        object_name: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> AuditEvent:
        return record(
            self.db,
            action,
            self.context,
            user=user,
            result=result,
            object_type=object_type,
            object_id=object_id,
            object_name=object_name,
            detail=detail,
        )


def result_for_status(status: int) -> AuditResult:
    """Resultado de una llamada según su código HTTP."""
    if status < 400:  # noqa: PLR2004
        return AuditResult.SUCCESS
    if status in {401, 403}:
        return AuditResult.DENIED
    return AuditResult.FAILURE


def purge(db: Session, retention_days: int, now: dt.datetime | None = None) -> int:
    """Borra los eventos de más de ``retention_days`` días y deja constancia de la purga.

    Es la única vía de borrado: SQL directo (el ORM no permite borrar eventos). No hace commit.
    """
    if retention_days <= 0:
        return 0
    cutoff = (now or utcnow()) - dt.timedelta(days=retention_days)
    result = cast(
        "CursorResult[Any]",
        db.execute(
            delete(AuditEvent).where(AuditEvent.occurred_at < cutoff),
            execution_options={"synchronize_session": False},
        ),
    )
    deleted = result.rowcount
    record(
        db,
        AuditAction.AUDIT_PURGE,
        AuditContext(),
        detail={"deleted": deleted, "before": cutoff.isoformat(), "retention_days": retention_days},
    )
    return int(deleted or 0)


def get_auditor(request: Request, db: SessionDep) -> Auditor:
    return Auditor(db, AuditContext.of(request))


AuditDep = Annotated[Auditor, Depends(get_auditor)]
