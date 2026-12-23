"""Cuadros de mando: CRUD, borrador/publicación, duplicado y datos de cada componente.

Permisos por objeto (``ObjectType.DASHBOARD``): ``view`` para verlo publicado, ``edit`` para el
borrador, publicar, compartir y borrar. Crear o duplicar exige ``dashboards.create``. Los datos de
un componente exigen además ver su dataset y se sirven con la seguridad de datos del usuario.
"""

from __future__ import annotations

import datetime as dt
from http import HTTPStatus
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

import pyarrow as pa
import structlog
from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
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
from cuadro_mando.dashboards.spec import (
    Component,
    DashboardSpec,
    FilterType,
    GlobalFilter,
    ValuesSource,
)
from cuadro_mando.datasets.export import ExportColumn, ExportFormat, ExportStats
from cuadro_mando.datasets.exporting import file_name, iter_bytes
from cuadro_mando.datasets.query import (
    Aggregate,
    AggregateFunc,
    DatasetQuery,
    DatasetQueryError,
    Filter,
    FilterOp,
    Order,
    run,
)
from cuadro_mando.datasets.security import data_policy
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import Dashboard, InternalTable, InternalTableRow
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
    system: bool = False
    """Cuadro del sistema (uso de la aplicación): no se puede borrar."""


class DashboardDetail(DashboardSummary):
    spec: DashboardSpec
    draft: bool
    """``spec`` es el borrador (solo para quien edita) o la versión publicada."""
    revision: int


class ComponentDataRequest(BaseModel):
    values: dict[str, Any] = Field(
        default={}, description="Valores de los filtros globales por id (si faltan, el inicial)."
    )


class ComponentExportRequest(ComponentDataRequest):
    format: ExportFormat
    csv_delimiter: Literal[",", ";", "\t"] = Field(
        default=",", description="Separador del CSV (Excel en español suele esperar «;»)."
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


class FilterOption(BaseModel):
    value: Any
    label: str | None = None
    """Texto a mostrar (tablas internas con columna de etiqueta); si no, se formatea `value`."""


class FilterValuesOut(BaseModel):
    options: list[FilterOption]
    value_type: str | None
    """Tipo de los valores (columna del dataset o de la tabla), para formatearlos."""
    truncated: bool
    """Hay más valores que los devueltos: hay que afinar la búsqueda."""


class FilterValuesRequest(BaseModel):
    source: ValuesSource
    q: Annotated[str, Field(max_length=200)] | None = None


MAX_OPTIONS = 500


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
        "system": dashboard.system_key is not None,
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


def _text(value: Any) -> str:
    """Texto con el que se busca un valor: los decimales enteros sin «.0»."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _dataset_values(  # noqa: PLR0917 (petición, contexto y origen)
    request: Request,
    db: Session,
    settings: Settings,
    principal: Principal,
    source: ValuesSource,
    q: str | None,
) -> FilterValuesOut:
    assert source.dataset_id is not None  # noqa: S101 (validado por ValuesSource)
    assert source.column is not None  # noqa: S101
    dataset, granted = get_dataset(db, principal, source.dataset_id, ObjectPermission.VIEW)
    snapshot = _current(db, dataset)
    if snapshot is None or snapshot.path is None:
        raise NoSnapshotError
    column = source.column
    types = {c.name: c.type for c in _columns(dataset, snapshot)}
    filters = [Filter(column=column, op=FilterOp.NOT_NULL)]
    if q and types.get(column) == "string":
        filters.append(Filter(column=column, op=FilterOp.CONTAINS, value=q))
    spec = DatasetQuery(
        group_by=[column],
        aggregates=[Aggregate(func=AggregateFunc.COUNT, alias="n")],
        filters=filters,
        order_by=[Order(column=column)],
        limit=MAX_OPTIONS + 1,
    )
    storage: Storage = request.app.state.storage
    try:
        result = run(
            storage.dataset(snapshot.path),
            spec,
            settings.datasets,
            data_policy(db, principal, dataset, granted),
        )
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
    values = [row[0] for row in result.rows]
    if q and types.get(column) != "string":
        values = [v for v in values if q.lower() in _text(v).lower()]
    return FilterValuesOut(
        options=[FilterOption(value=v) for v in values[:MAX_OPTIONS]],
        value_type=str(types.get(column)) if column in types else None,
        truncated=len(values) > MAX_OPTIONS,
    )


def _table_values(
    db: Session, principal: Principal, source: ValuesSource, q: str | None
) -> FilterValuesOut:
    assert source.table_id is not None  # noqa: S101 (validado por ValuesSource)
    assert source.value_column is not None  # noqa: S101
    table = db.get(InternalTable, source.table_id)
    if table is None or ObjectPermission.VIEW not in object_permissions(
        db, principal, ObjectType.TABLE, table.id
    ):
        raise NotFoundError("La tabla interna no existe")
    types = {c["name"]: c.get("type", "string") for c in table.columns}
    if source.value_column not in types or (
        source.label_column and source.label_column not in types
    ):
        raise InvalidSpecError("La columna no existe en la tabla interna")
    seen: dict[str, FilterOption] = {}
    needle = (q or "").lower()
    for data in db.scalars(
        select(InternalTableRow.data)
        .where(InternalTableRow.table_id == table.id)
        .order_by(InternalTableRow.id)
    ):
        value = data.get(source.value_column)
        if value is None:
            continue
        label = data.get(source.label_column) if source.label_column else None
        text = str(label if label is not None else value)
        if needle and needle not in text.lower() and needle not in str(value).lower():
            continue
        seen.setdefault(repr(value), FilterOption(value=value, label=text if label else None))
    options = sorted(seen.values(), key=lambda o: (o.label or str(o.value)).lower())
    return FilterValuesOut(
        options=options[:MAX_OPTIONS],
        value_type=types[source.value_column],
        truncated=len(options) > MAX_OPTIONS,
    )


def filter_values(  # noqa: PLR0917 (petición, contexto y origen)
    request: Request,
    db: Session,
    settings: Settings,
    principal: Principal,
    source: ValuesSource,
    q: str | None,
) -> FilterValuesOut:
    """Opciones de un filtro de valores, con la seguridad de datos de quien las pide."""
    if source.dataset_id is not None:
        return _dataset_values(request, db, settings, principal, source, q)
    return _table_values(db, principal, source, q)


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
    if dashboard.system_key is not None:
        raise ConflictError(
            "Los cuadros del sistema no se pueden borrar (sí despublicar)", code="system_object"
        )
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


def _batch(data: ComponentDataOut) -> pa.RecordBatch:
    columns = list(zip(*data.rows, strict=True)) if data.rows else [() for _ in data.columns]
    return pa.record_batch(
        [pa.array(list(values)) for values in columns], names=[c.name for c in data.columns]
    )


@router.post(
    "/{dashboard_id}/components/{component_id}/export",
    summary="Descargar los datos de un componente",
    description="Los mismos datos que `/data` (filtros, seguridad de datos y límite del "
    "componente) como CSV, JSON o Excel, con las etiquetas y formatos de las columnas. Exige "
    "permiso de descarga sobre el dataset. Cabecera `X-Row-Count`.",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/csv": {}, "application/json": {}, ExportFormat.XLSX.media_type: {}},
            "description": "El fichero.",
        },
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
def export_component(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    dashboard_id: int,
    component_id: str,
    body: ComponentExportRequest,
    db: SessionDep,
    settings: SettingsDep,
    principal: DashboardViewer,
    audit: AuditDep,
    draft: Annotated[bool, Query()] = False,
) -> StreamingResponse:
    dashboard = _get(db, dashboard_id)
    permissions = object_permissions(db, principal, ObjectType.DASHBOARD, dashboard.id)
    raw, _ = _visible_spec(dashboard, permissions, draft)
    spec = DashboardSpec.model_validate(raw)
    component = spec.component(component_id)
    if component is None:
        raise NotFoundError("El componente no existe")
    if component.data is None:
        raise InvalidSpecError("El componente no tiene datos")
    get_dataset(db, principal, component.data.dataset_id, ObjectPermission.DOWNLOAD)
    data = component_data(request, db, settings, principal, component, spec.filters, body.values)
    columns = [ExportColumn(c.name, c.type, c.label, c.format) for c in data.columns]
    name = file_name(f"{dashboard.name} {component.title or component.id}", body.format)
    _audit(
        audit,
        AuditAction.DASHBOARD_EXPORT,
        principal,
        dashboard,
        detail={"component": component.id, "format": body.format.value, "rows": len(data.rows)},
    )
    db.commit()
    content = iter_bytes(
        body.format, columns, [_batch(data)], ExportStats(), csv_delimiter=body.csv_delimiter
    )
    return StreamingResponse(
        content,
        media_type=body.format.media_type,
        headers={
            "Content-Disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{name}",
            "X-Row-Count": str(len(data.rows)),
        },
    )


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


@router.get(
    "/{dashboard_id}/filters/{filter_id}/values",
    response_model=FilterValuesOut,
    summary="Opciones de un filtro de valores",
    description="Valores distintos de la columna de origen (dataset, con la seguridad de datos "
    f"del usuario, o tabla interna), que contengan `q`. Como mucho {MAX_OPTIONS}.",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def dashboard_filter_values(  # noqa: PLR0917 (petición, ruta y dependencias)
    request: Request,
    dashboard_id: int,
    filter_id: str,
    db: SessionDep,
    settings: SettingsDep,
    principal: DashboardViewer,
    q: Annotated[str | None, Query(max_length=200)] = None,
    draft: Annotated[bool, Query()] = False,
) -> FilterValuesOut:
    dashboard = _get(db, dashboard_id)
    permissions = object_permissions(db, principal, ObjectType.DASHBOARD, dashboard.id)
    raw, _ = _visible_spec(dashboard, permissions, draft)
    spec = DashboardSpec.model_validate(raw)
    flt = next((f for f in spec.filters if f.id == filter_id), None)
    if flt is None:
        raise NotFoundError("El filtro no existe")
    if flt.type != FilterType.VALUES or flt.source is None:
        raise InvalidSpecError("El filtro no tiene lista de valores")
    return filter_values(request, db, settings, principal, flt.source, q)


@router.post(
    "/filter-values",
    response_model=FilterValuesOut,
    summary="Opciones de un origen de valores (editor)",
    description="Como `/{id}/filters/{fid}/values`, para un filtro aún sin guardar.",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def preview_filter_values(
    request: Request,
    body: FilterValuesRequest,
    db: SessionDep,
    settings: SettingsDep,
    principal: CurrentPrincipal,
) -> FilterValuesOut:
    return filter_values(request, db, settings, principal, body.source, body.q)
