"""Destinos de los envíos (#100): carpetas de red, FTP, SFTP y servicios REST.

Los gestiona quien tiene *Gestionar conexiones*, como los servidores y las credenciales (que se
comparten con las fuentes de datos). Quien programa envíos ve la lista reducida de destinos
activos (``GET /delivery-targets/available``) para elegir uno.
"""

from __future__ import annotations

import datetime as dt
from http import HTTPStatus
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import AppError, ConflictError, ErrorResponse, NotFoundError
from cuadro_mando.api.v1.connections import ConnectionsAdmin, CredentialRef, Description, Name
from cuadro_mando.api.v1.schemas import StepOut
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType, AuditResult
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import Permission, Principal
from cuadro_mando.crypto import SecretBox
from cuadro_mando.db.models import DbCredential, DeliveryKind, DeliveryTarget, QueryDelivery
from cuadro_mando.deliveries import targets
from cuadro_mando.diagnostics import Diagnosis, StepStatus

log = structlog.get_logger(__name__)
router = APIRouter(
    prefix="/delivery-targets",
    tags=["envíos"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)

TargetReader = Annotated[
    Principal,
    require(Permission.CONNECTIONS_MANAGE, Permission.DELIVERIES_MANAGE, any_of=True),
]


class InvalidTargetError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_target"


class TargetIn(BaseModel):
    name: Annotated[str, Name]
    description: Annotated[str, Description] | None = None
    kind: DeliveryKind = Field(
        description="«smb» (carpeta de red), «ftp», «sftp» o «rest» (servicio web)."
    )
    address: Annotated[str, Field(min_length=1, max_length=2000)] = Field(
        description="Carpeta de red: \\\\servidor\\recurso[\\carpeta]; FTP: "
        "ftp://servidor[:puerto]/carpeta; SFTP: sftp://servidor[:puerto]/carpeta; REST: la "
        "URL a la que se envía (http:// o https://)."
    )
    credential_id: int | None = Field(
        default=None, description="Obligatoria salvo en REST sin autenticación."
    )
    options: dict[str, Any] = Field(
        default_factory=dict,
        description="Carpeta de red: port y encrypt. FTP: tls, tls_verify, ca_pem y passive. "
        "SFTP: host_key (huella SHA256:… aceptada; sin ella no se entrega). REST: method, "
        "body (multipart o file), field_name, auth (none, basic, bearer, api_key u oauth2), "
        "api_key_name, api_key_in, token_url, scope, headers, proxy, tls_verify, ca_pem, "
        "test_path y timeout_seconds.",
    )
    is_active: bool = True


class TargetTest(BaseModel):
    kind: DeliveryKind
    address: Annotated[str, Field(min_length=1, max_length=2000)]
    credential_id: int | None = None
    options: dict[str, Any] = Field(default_factory=dict)


class TargetOut(BaseModel):
    id: int
    name: str
    description: str | None
    kind: DeliveryKind
    address: str
    credential: CredentialRef | None
    options: dict[str, Any]
    is_active: bool
    delivery_count: int = Field(description="Envíos que lo usan.")
    updated_at: dt.datetime

    @classmethod
    def of(cls, target: DeliveryTarget, delivery_count: int) -> TargetOut:
        c = target.credential
        return cls(
            id=target.id,
            name=target.name,
            description=target.description,
            kind=DeliveryKind(target.kind),
            address=target.address,
            credential=CredentialRef(id=c.id, name=c.name, username=c.username) if c else None,
            options=target.options or {},
            is_active=target.is_active,
            delivery_count=delivery_count,
            updated_at=target.updated_at,
        )


class TargetSummary(BaseModel):
    id: int
    name: str
    description: str | None
    kind: DeliveryKind
    address: str


class TargetTestResult(BaseModel):
    ok: bool
    duration_ms: int
    steps: list[StepOut]

    @classmethod
    def of(cls, diagnosis: Diagnosis) -> TargetTestResult:
        return cls(
            ok=diagnosis.ok,
            duration_ms=diagnosis.duration_ms,
            steps=[StepOut.of(s) for s in diagnosis.steps],
        )


def _box(request: Request) -> SecretBox:
    box: SecretBox = request.app.state.secret_box
    return box


def _target(db: Session, target_id: int) -> DeliveryTarget:
    target = db.get(DeliveryTarget, target_id)
    if target is None:
        raise NotFoundError("El destino no existe")
    return target


def _credential(db: Session, credential_id: int | None) -> DbCredential | None:
    if credential_id is None:
        return None
    credential = db.get(DbCredential, credential_id)
    if credential is None:
        raise NotFoundError("La credencial no existe")
    return credential


def _usage(db: Session) -> dict[int, int]:
    rows = db.execute(
        select(QueryDelivery.target_id, func.count())
        .where(QueryDelivery.target_id.is_not(None))
        .group_by(QueryDelivery.target_id)
    )
    return {int(k): int(v) for k, v in rows.all() if k is not None}


def _ensure_name_free(db: Session, name: str, exclude: int | None) -> None:
    stmt = select(DeliveryTarget.id).where(func.lower(DeliveryTarget.name) == name.strip().lower())
    if exclude is not None:
        stmt = stmt.where(DeliveryTarget.id != exclude)
    if db.scalar(stmt) is not None:
        raise ConflictError("Ya existe otro destino con ese nombre", code="name_taken")


def _checked(
    body: TargetIn | TargetTest, credential: DbCredential | None
) -> tuple[str, dict[str, Any]]:
    try:
        address, options = targets.check_target(body.kind, body.address, body.options)
        targets.check_credential(body.kind, credential, options)
    except ValueError as exc:
        raise InvalidTargetError(str(exc)) from exc
    return address, options


def _config(target: DeliveryTarget) -> dict[str, Any]:
    return {
        "name": target.name,
        "kind": target.kind,
        "address": target.address,
        "credential_id": target.credential_id,
        "options": target.options,
        "is_active": target.is_active,
    }


def _audit(
    audit: AuditDep,
    action: AuditAction,
    actor: Principal,
    target: DeliveryTarget,
    detail: dict[str, Any] | None = None,
    *,
    result: AuditResult = AuditResult.SUCCESS,
) -> None:
    audit(
        action,
        actor.user,
        object_type=AuditObjectType.DELIVERY_TARGET,
        object_id=target.id,
        object_name=target.name,
        detail=detail,
        result=result,
    )


def _diagnose(  # noqa: PLR0917 (lo que se prueba)
    box: SecretBox,
    settings: SettingsDep,
    kind: DeliveryKind,
    address: str,
    options: dict[str, Any],
    credential: DbCredential | None,
) -> TargetTestResult:
    try:
        secret = targets.secret_for(box, credential, kind, options)
    except targets.TargetError as exc:
        raise InvalidTargetError(str(exc)) from exc
    timeout = settings.connections.test_timeout_seconds
    return TargetTestResult.of(targets.diagnose(kind, address, options, secret, timeout))


def _test_detail(result: TargetTestResult) -> dict[str, Any] | None:
    failed = next((s for s in result.steps if s.status == StepStatus.FAILED), None)
    return {"step": failed.key, "error": failed.message} if failed else None


_TEST_DESCRIPTION = (
    "Por pasos: DNS, conexión, TLS o huella SSH, inicio de sesión y escritura de un fichero de "
    "prueba, que se borra. En SFTP, el paso «host_key» lleva la huella en detail.fingerprint. "
    "En REST no se envían datos: DNS, TCP, TLS, el token OAuth2 y un GET a test_path, si lo hay."
)


@router.get("", response_model=list[TargetOut], summary="Listar destinos")
def list_targets(db: SessionDep, _: ConnectionsAdmin) -> list[TargetOut]:
    usage = _usage(db)
    found = db.scalars(select(DeliveryTarget).order_by(DeliveryTarget.name))
    return [TargetOut.of(t, usage.get(t.id, 0)) for t in found]


@router.get(
    "/available",
    response_model=list[TargetSummary],
    summary="Destinos activos para usar en los envíos",
)
def available_targets(db: SessionDep, _: TargetReader) -> list[TargetSummary]:
    found = db.scalars(
        select(DeliveryTarget)
        .where(DeliveryTarget.is_active == true())
        .order_by(DeliveryTarget.name)
    )
    return [
        TargetSummary(
            id=t.id,
            name=t.name,
            description=t.description,
            kind=DeliveryKind(t.kind),
            address=t.address,
        )
        for t in found
    ]


@router.post(
    "",
    response_model=TargetOut,
    status_code=HTTPStatus.CREATED,
    summary="Crear un destino",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def create_target(
    body: TargetIn, db: SessionDep, actor: ConnectionsAdmin, audit: AuditDep
) -> TargetOut:
    _ensure_name_free(db, body.name, None)
    credential = _credential(db, body.credential_id)
    address, options = _checked(body, credential)
    target = DeliveryTarget(
        name=body.name.strip(),
        description=body.description or None,
        kind=body.kind,
        address=address,
        credential=credential,
        options=options,
        is_active=body.is_active,
    )
    db.add(target)
    db.flush()
    _audit(audit, AuditAction.DELIVERY_TARGET_CREATE, actor, target, _config(target))
    return TargetOut.of(target, 0)


@router.post(
    "/test",
    response_model=TargetTestResult,
    summary="Probar un destino sin guardarlo",
    description=_TEST_DESCRIPTION,
    responses={422: {"model": ErrorResponse}},
)
def try_unsaved_target(
    request: Request, body: TargetTest, db: SessionDep, settings: SettingsDep, _: ConnectionsAdmin
) -> TargetTestResult:
    credential = _credential(db, body.credential_id)
    return _diagnose(_box(request), settings, body.kind, body.address, body.options, credential)


@router.put(
    "/{target_id}",
    response_model=TargetOut,
    summary="Cambiar un destino",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def update_target(
    target_id: int, body: TargetIn, db: SessionDep, actor: ConnectionsAdmin, audit: AuditDep
) -> TargetOut:
    target = _target(db, target_id)
    _ensure_name_free(db, body.name, target.id)
    credential = _credential(db, body.credential_id)
    address, options = _checked(body, credential)
    if body.kind != target.kind and _usage(db).get(target.id):
        raise ConflictError("No se puede cambiar el tipo de un destino en uso", code="in_use")
    before = _config(target)
    target.name = body.name.strip()
    target.description = body.description or None
    target.kind = body.kind
    target.address = address
    target.credential = credential
    target.options = options
    target.is_active = body.is_active
    db.flush()
    after = _config(target)
    changes = {k: {"before": before[k], "after": v} for k, v in after.items() if before[k] != v}
    _audit(audit, AuditAction.DELIVERY_TARGET_UPDATE, actor, target, {"changes": changes})
    return TargetOut.of(target, _usage(db).get(target.id, 0))


@router.post(
    "/{target_id}/test",
    response_model=TargetTestResult,
    summary="Probar un destino",
    description=_TEST_DESCRIPTION,
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def try_saved_target(  # noqa: PLR0917 (ruta y dependencias)
    request: Request,
    target_id: int,
    db: SessionDep,
    settings: SettingsDep,
    actor: ConnectionsAdmin,
    audit: AuditDep,
) -> TargetTestResult:
    target = _target(db, target_id)
    result = _diagnose(
        _box(request),
        settings,
        DeliveryKind(target.kind),
        target.address,
        target.options,
        target.credential,
    )
    _audit(
        audit,
        AuditAction.DELIVERY_TARGET_TEST,
        actor,
        target,
        _test_detail(result),
        result=AuditResult.SUCCESS if result.ok else AuditResult.FAILURE,
    )
    log.info("destino_probado", destino=target.name, ok=result.ok)
    return result


@router.delete(
    "/{target_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar un destino",
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def delete_target(target_id: int, db: SessionDep, actor: ConnectionsAdmin, audit: AuditDep) -> None:
    target = _target(db, target_id)
    if _usage(db).get(target.id):
        raise ConflictError("El destino lo usa algún envío", code="in_use")
    _audit(audit, AuditAction.DELIVERY_TARGET_DELETE, actor, target, _config(target))
    db.delete(target)
