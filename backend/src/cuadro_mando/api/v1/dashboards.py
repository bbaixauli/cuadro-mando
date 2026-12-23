"""Cuadros de mando: CRUD, borrador/publicación, duplicado y datos de cada componente.

Permisos por objeto (``ObjectType.DASHBOARD``): ``view`` para verlo publicado, ``edit`` para el
borrador, publicar, compartir y borrar. Crear o duplicar exige ``dashboards.create``. Los datos de
un componente exigen además ver su dataset y se sirven con la seguridad de datos del usuario.
"""

from __future__ import annotations

import datetime as dt
from http import HTTPStatus
from typing import Annotated, Any
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import AppError, ConflictError, ErrorResponse, NotFoundError
from cuadro_mando.api.v1.datasets import (
    DatasetColumn,
    NoSnapshotError,
    _columns,
    _current,
    query_error,
)
from cuadro_mando.api.v1.datasets import _get as get_dataset
from cuadro_mando.api.v1.queries import OwnerRef
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.authz import accessible_object_ids, delete_object_grants, object_permissions
from cuadro_mando.auth.deps import CurrentPrincipal, require, require_object
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Permission, Principal
from cuadro_mando.config import Settings
from cuadro_mando.dashboards.data import component_query, measure_alias
from cuadro_mando.dashboards.spec import Component, DashboardSpec, GlobalFilter
from cuadro_mando.datasets.query import DatasetQueryError, run
from cuadro_mando.datasets.security import data_policy
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import Dashboard, InternalTable
from cuadro_mando.db.types import utcnow

log = structlog.get_logger(__name__)
router = APIRouter(
    prefix="/dashboards",
    tags=["cuadros de mando"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)

DashboardCreator = Annotated[Principal, require(Permission.DASHBOARDS_CREATE)]
DashboardViewer = Annotated[
    Principal, require_object(ObjectType.DASHBOARD, ObjectPermission.VIEW, "dashboard_id")
]
DashboardEditor = Annotated[
    Principal, require_object(ObjectType.DASHBOARD, ObjectPermission.EDIT, "dashboard_id")
]

Name = Annotated[str, Field(min_length=1, max_length=200)]
Description = Annotated[str, Field(max_length=1000)]


class InvalidSpecError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_spec"


class DashboardCreate(BaseModel):
    name: Name
    description: Description | None = None
    spec: DashboardSpec = DashboardSpec()


class DashboardUpdate(BaseModel):
    name: Name
    description: Description | None = None
    spec: DashboardSpec
    revision: int = Field(description="La que se leyó: si alguien ha guardado después, 409.")


class DuplicateRequest(BaseModel):
    name: Name


class DashboardSummary(BaseModel):
    id: int
    name: str
    description: str | None
    owner: OwnerRef | None
    updated_at: dt.datetime
    published_at: dt.datetime | None
    unpublished_changes: bool
    """El borrador difiere de lo publicado (o no se ha publicado)."""
    permissions: list[ObjectPermission]


class DashboardDetail(DashboardSummary):
    spec: DashboardSpec
    draft: bool
    """``spec`` es el borrador (solo para quien edita) o la versión publicada."""
    revision: int


class ComponentDataRequest(BaseModel):
    values: dict[str, Any] = Field(
        default={}, description="Valores de los filtros globales por id (si faltan, el inicial)."
    )


class ComponentPreviewRequest(ComponentDataRequest):
    component: Component
    filters: list[GlobalFilter] = []


class ComponentDataOut(BaseModel):
    columns: list[DatasetColumn]
    """Dimensiones y medidas (``m0``, ``m1``…), con su etiqueta y formato."""
    rows: list[list[Any]]
    limit: int
    snapshot_finished_at: dt.datetime | None


# --- Ayudas --------------------------------------------------------------------------------------


def _get(db: Session, dashboard_id: int) -> Dashboard:
    dashboard = db.get(Dashboard, dashboard_id)
    if dashboard is None:
        raise NotFoundError("El cuadro de mando no existe")
    return dashboard


def _ensure_name_free(db: Session, name: str, exclude: int | None = None) -> None:
    stmt = select(Dashboard.id).where(func.lower(Dashboard.name) == name.lower())
    if exclude is not None:
        stmt = stmt.where(Dashboard.id != exclude)
    if db.scalar(stmt) is not None:
        raise ConflictError("Ya existe un cuadro de mando con ese nombre", code="name_taken")


def _check_sources(db: Session, principal: Principal, spec: DashboardSpec) -> None:
    """Quien guarda puede ver todos los datasets y tablas que usa la especificación."""
    for dataset_id in sorted(spec.dataset_ids()):
        try:
            get_dataset(db, principal, dataset_id, ObjectPermission.VIEW)
        except AppError:
            raise InvalidSpecError(f"El dataset {dataset_id} no existe") from None
    for table_id in sorted(spec.table_ids()):
        if db.get(InternalTable, table_id) is None or ObjectPermission.VIEW not in (
            object_permissions(db, principal, ObjectType.TABLE, table_id)
        ):
            raise InvalidSpecError(f"La tabla interna {table_id} no existe")


def _summary_fields(
    dashboard: Dashboard, permissions: frozenset[ObjectPermission]
) -> dict[str, Any]:
    owner = dashboard.owner
    return {
        "id": dashboard.id,
        "name": dashboard.name,
        "description": dashboard.description,
        "owner": OwnerRef(id=owner.id, username=owner.username, display_name=owner.display_name)
        if owner
        else None,
        "updated_at": dashboard.updated_at,
        "published_at": dashboard.published_at,
        "unpublished_changes": dashboard.published_spec != dashboard.spec,
        "permissions": sorted(permissions, key=list(ObjectPermission).index),
    }


def _visible_spec(
    dashboard: Dashboard, permissions: frozenset[ObjectPermission], draft: bool
) -> tuple[dict[str, Any], bool]:
    """La especificación que ve el usuario: el borrador si edita y lo pide (o no hay versión
    publicada); si no, la publicada. Sin publicar, quien no edita no lo ve."""
    can_edit = ObjectPermission.EDIT in permissions
    if can_edit and (draft or dashboard.published_spec is None):
        return dashboard.spec, True
    if dashboard.published_spec is None:
        raise NotFoundError("El cuadro de mando no está publicado")
    return dashboard.published_spec, False


def _detail(
    db: Session, principal: Principal, dashboard: Dashboard, *, draft: bool
) -> DashboardDetail:
    permissions = object_permissions(db, principal, ObjectType.DASHBOARD, dashboard.id)
    spec, is_draft = _visible_spec(dashboard, permissions, draft)
    return DashboardDetail(
        **_summary_fields(dashboard, permissions),
        spec=DashboardSpec.model_validate(spec),
        draft=is_draft,
        revision=dashboard.revision,
    )


def _audit(
    audit: AuditDep,
    action: AuditAction,
    actor: Principal,
    dashboard: Dashboard,
    detail: dict[str, Any] | None = None,
) -> None:
    audit(
        action,
        actor.user,
        object_type=AuditObjectType.DASHBOARD,
        object_id=dashboard.id,
        object_name=dashboard.name,
        detail=detail,
    )


def _today(settings: Settings) -> dt.date:
    return dt.datetime.now(ZoneInfo(settings.worker.timezone)).date()


def component_data(  # noqa: PLR0917 (componente, filtros y contexto)
    request: Request,
    db: Session,
    settings: Settings,
    principal: Principal,
    component: Component,
    filters: list[GlobalFilter],
    values: dict[str, Any],
) -> ComponentDataOut:
    """Datos de un componente con los filtros globales y la seguridad de datos del usuario."""
    if component.data is None:
        raise InvalidSpecError("El componente no tiene datos")
    dataset, granted = get_dataset(db, principal, component.data.dataset_id, ObjectPermission.VIEW)
    snapshot = _current(db, dataset)
    if snapshot is None or snapshot.path is None:
        raise NoSnapshotError
    storage: Storage = request.app.state.storage
    try:
        spec = component_query(component, filters, values, _today(settings))
        result = run(
            storage.dataset(snapshot.path),
            spec,
            settings.datasets,
            data_policy(db, principal, dataset, granted),
        )
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
    meta = {c.name: c for c in _columns(dataset, snapshot)}
    measures = {measure_alias(i): m for i, m in enumerate(component.data.measures)}
    columns = []
    for name, type_ in result.columns:
        if name in measures:
            m = measures[name]
            column_label = meta[m.column].label if m.column and m.column in meta else None
            label = m.label or (f"{m.func} {column_label or m.column}" if m.column else str(m.func))
            source_format = meta[m.column].format if m.column and m.column in meta else None
            columns.append(
                DatasetColumn(
                    name=name,
                    type=type_,
                    label=label,
                    format=m.format
                    or (source_format if m.func in {"sum", "avg", "min", "max"} else None),
                )
            )
        elif name in meta:
            columns.append(meta[name].model_copy(update={"type": type_}))
        else:
            columns.append(DatasetColumn(name=name, type=type_))
    return ComponentDataOut(
        columns=columns,
        rows=result.rows,
        limit=result.limit,
        snapshot_finished_at=snapshot.finished_at,
    )


# --- Endpoints -----------------------------------------------------------------------------------


@router.get(
    "/schema",
    summary="Esquema JSON de la especificación",
    description="JSON Schema de `DashboardSpec` (versión actual de la especificación).",
)
def spec_schema(_: CurrentPrincipal) -> dict[str, Any]:
    return DashboardSpec.model_json_schema()


@router.get("", response_model=list[DashboardSummary], summary="Listar cuadros de mando")
def list_dashboards(db: SessionDep, principal: CurrentPrincipal) -> list[DashboardSummary]:
    """Los que el usuario puede ver: publicados, o también en borrador si los edita."""
    stmt = select(Dashboard).order_by(func.lower(Dashboard.name))
    ids = accessible_object_ids(db, principal, ObjectType.DASHBOARD, ObjectPermission.VIEW)
    if ids is not None:
        if not ids:
            return []
        stmt = stmt.where(Dashboard.id.in_(sorted(ids)))
    result = []
    for dashboard in db.scalars(stmt):
        permissions = object_permissions(db, principal, ObjectType.DASHBOARD, dashboard.id)
        if dashboard.published_spec is not None or ObjectPermission.EDIT in permissions:
            result.append(DashboardSummary(**_summary_fields(dashboard, permissions)))
    return result


@router.post(
    "",
    response_model=DashboardDetail,
    status_code=HTTPStatus.CREATED,
    summary="Crear un cuadro de mando",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def create_dashboard(
    body: DashboardCreate, db: SessionDep, actor: DashboardCreator, audit: AuditDep
) -> DashboardDetail:
    _ensure_name_free(db, body.name)
    _check_sources(db, actor, body.spec)
    dashboard = Dashboard(
        name=body.name,
        description=body.description,
        spec=body.spec.model_dump(mode="json"),
        owner=actor.user,
        revision=1,
    )
    db.add(dashboard)
    db.flush()
    _audit(audit, AuditAction.DASHBOARD_CREATE, actor, dashboard)
    log.info("cuadro_creado", cuadro=dashboard.name, por=actor.username)
    return _detail(db, actor, dashboard, draft=True)


@router.get(
    "/{dashboard_id}",
    response_model=DashboardDetail,
    summary="Obtener un cuadro de mando",
    description="Con `draft=true`, quien edita recibe el borrador. Ver la versión publicada "
    "se audita (`dashboard.view`).",
)
def get_dashboard(
    dashboard_id: int,
    db: SessionDep,
    principal: DashboardViewer,
    audit: AuditDep,
    draft: Annotated[bool, Query()] = False,
) -> DashboardDetail:
    dashboard = _get(db, dashboard_id)
    detail = _detail(db, principal, dashboard, draft=draft)
    if not detail.draft:
        _audit(audit, AuditAction.DASHBOARD_VIEW, principal, dashboard)
    return detail


@router.put(
    "/{dashboard_id}",
    response_model=DashboardDetail,
    summary="Guardar el borrador",
    description="Sustituye nombre, descripción y especificación del borrador. Si `revision` no "
    "es la actual (otra persona ha guardado después), 409 `revision_conflict`.",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def update_dashboard(
    dashboard_id: int,
    body: DashboardUpdate,
    db: SessionDep,
    actor: DashboardEditor,
    audit: AuditDep,
) -> DashboardDetail:
    dashboard = db.get(Dashboard, dashboard_id, with_for_update=True)
    if dashboard is None:
        raise NotFoundError("El cuadro de mando no existe")
    if body.revision != dashboard.revision:
        raise ConflictError(
            "Otra persona ha guardado el cuadro de mando después de que lo abrieras",
            code="revision_conflict",
            detail={"revision": dashboard.revision},
        )
    _ensure_name_free(db, body.name, exclude=dashboard.id)
    _check_sources(db, actor, body.spec)
    dashboard.name = body.name
    dashboard.description = body.description
    dashboard.spec = body.spec.model_dump(mode="json")
    dashboard.revision += 1
    db.flush()
    _audit(audit, AuditAction.DASHBOARD_UPDATE, actor, dashboard, {"revision": dashboard.revision})
    return _detail(db, actor, dashboard, draft=True)


@router.post(
    "/{dashboard_id}/publish",
    response_model=DashboardDetail,
    summary="Publicar el borrador",
    description="Quien solo puede verlo pasa a ver esta versión.",
)
def publish_dashboard(
    dashboard_id: int, db: SessionDep, actor: DashboardEditor, audit: AuditDep
) -> DashboardDetail:
    dashboard = _get(db, dashboard_id)
    _check_sources(db, actor, DashboardSpec.model_validate(dashboard.spec))
    dashboard.published_spec = dashboard.spec
    dashboard.published_at = utcnow()
    db.flush()
    _audit(audit, AuditAction.DASHBOARD_PUBLISH, actor, dashboard, {"revision": dashboard.revision})
    return _detail(db, actor, dashboard, draft=True)


@router.post(
    "/{dashboard_id}/unpublish",
    response_model=DashboardDetail,
    summary="Retirar la publicación",
    description="Vuelve a ser solo un borrador: quien no lo edita deja de verlo.",
)
def unpublish_dashboard(
    dashboard_id: int, db: SessionDep, actor: DashboardEditor, audit: AuditDep
) -> DashboardDetail:
    dashboard = _get(db, dashboard_id)
    dashboard.published_spec = None
    dashboard.published_at = None
    db.flush()
    _audit(audit, AuditAction.DASHBOARD_UNPUBLISH, actor, dashboard)
    return _detail(db, actor, dashboard, draft=True)


@router.post(
    "/{dashboard_id}/duplicate",
    response_model=DashboardDetail,
    status_code=HTTPStatus.CREATED,
    summary="Duplicar un cuadro de mando",
    description="Crea un borrador nuevo, propiedad de quien duplica, con la especificación que "
    "este ve (el borrador si edita el original; si no, la publicada).",
    responses={409: {"model": ErrorResponse}},
)
def duplicate_dashboard(  # noqa: PLR0917 (ruta, cuerpo y dependencias)
    dashboard_id: int,
    body: DuplicateRequest,
    db: SessionDep,
    actor: DashboardCreator,
    viewer: DashboardViewer,
    audit: AuditDep,
) -> DashboardDetail:
    source = _get(db, dashboard_id)
    permissions = object_permissions(db, viewer, ObjectType.DASHBOARD, source.id)
    spec, _ = _visible_spec(source, permissions, draft=True)
    _ensure_name_free(db, body.name)
    copy = Dashboard(
        name=body.name,
        description=source.description,
        spec=spec,
        owner=actor.user,
        revision=1,
    )
    db.add(copy)
    db.flush()
    _audit(audit, AuditAction.DASHBOARD_CREATE, actor, copy, {"duplicate_of": source.id})
    return _detail(db, actor, copy, draft=True)


@router.delete(
    "/{dashboard_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar un cuadro de mando",
)
def delete_dashboard(
    dashboard_id: int, db: SessionDep, actor: DashboardEditor, audit: AuditDep
) -> None:
    dashboard = _get(db, dashboard_id)
    _audit(audit, AuditAction.DASHBOARD_DELETE, actor, dashboard)
    delete_object_grants(db, ObjectType.DASHBOARD, dashboard.id)
    db.delete(dashboard)
    log.info("cuadro_borrado", cuadro=dashboard.name, por=actor.username)


@router.post(
    "/{dashboard_id}/components/{component_id}/data",
    response_model=ComponentDataOut,
    summary="Datos de un componente",
    description="Aplica los filtros propios del componente, los globales que lo afectan (con "
    "`values` o sus valores iniciales) y la seguridad de datos del usuario, que necesita ver el "
    "dataset. Con `draft=true` (quien edita), del borrador.",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def dashboard_component_data(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    dashboard_id: int,
    component_id: str,
    body: ComponentDataRequest,
    db: SessionDep,
    settings: SettingsDep,
    principal: DashboardViewer,
    draft: Annotated[bool, Query()] = False,
) -> ComponentDataOut:
    dashboard = _get(db, dashboard_id)
    permissions = object_permissions(db, principal, ObjectType.DASHBOARD, dashboard.id)
    raw, _ = _visible_spec(dashboard, permissions, draft)
    spec = DashboardSpec.model_validate(raw)
    component = spec.component(component_id)
    if component is None:
        raise NotFoundError("El componente no existe")
    return component_data(request, db, settings, principal, component, spec.filters, body.values)


@router.post(
    "/preview",
    response_model=ComponentDataOut,
    summary="Vista previa de un componente",
    description="Datos de un componente aún sin guardar (para el editor). Solo exige poder ver "
    "su dataset, como `/datasets/{id}/query`.",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def preview_component(
    request: Request,
    body: ComponentPreviewRequest,
    db: SessionDep,
    settings: SettingsDep,
    principal: CurrentPrincipal,
) -> ComponentDataOut:
    return component_data(
        request, db, settings, principal, body.component, body.filters, body.values
    )
