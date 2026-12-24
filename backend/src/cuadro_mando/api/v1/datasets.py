"""Datasets: metadatos, snapshots y consultas sobre los datos materializados.

Los datasets de una consulta tienen los permisos de la consulta (``view`` para leer los datos).
Las consultas se ejecutan con DuckDB sobre el último snapshot correcto, nunca contra la fuente.

Los **datasets combinados** (cruces de otros datasets, ver ``datasets.combined``) los crea quien
tiene ``queries.create``, que pasa a ser su propietario, y se comparten como objetos ``dataset``.
Para leerlos hace falta además el mismo permiso sobre cada dataset que cruzan, y a cada uno se le
aplica la seguridad de datos del usuario. Todas las lecturas pasan por ``resolve``.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import AppError, ErrorResponse, ForbiddenError, NotFoundError
from cuadro_mando.audit import AuditAction, AuditDep, AuditObjectType
from cuadro_mando.auth.authz import accessible_object_ids, delete_object_grants, object_permissions
from cuadro_mando.auth.deps import require, require_scope
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Permission, Principal
from cuadro_mando.auth.tokens import TokenScope
from cuadro_mando.config import Settings
from cuadro_mando.datasets.combined import (
    CombinedDefinition,
    CombinedSource,
    Component,
    combined_policy,
)
from cuadro_mando.datasets.query import (
    AnySource,
    DataPolicy,
    DataPolicyError,
    DatasetQuery,
    DatasetQueryError,
    run,
)
from cuadro_mando.datasets.retention import RetentionReason
from cuadro_mando.datasets.security import data_policy
from cuadro_mando.datasets.snapshots import dataset_retention
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.datasets.system import AUDIT_KEY, AUDIT_META
from cuadro_mando.db.models import Dataset, DatasetKind, DatasetSnapshot, SnapshotStatus
from cuadro_mando.queries.params import ColumnType

DataReader = Annotated[Principal, require_scope(TokenScope.READ)]
"""Usuario de la sesión web o de un token de API con ámbito ``read``."""
CombinedCreator = Annotated[Principal, require(Permission.QUERIES_CREATE)]

router = APIRouter(
    prefix="/datasets",
    tags=["datasets"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)


class NoSnapshotError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "no_snapshot"

    def __init__(self) -> None:
        super().__init__("El dataset todavía no tiene datos: hay que ejecutar la consulta")


class InvalidDatasetQueryError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_dataset_query"


class DataPolicyDeniedError(AppError):
    status_code = HTTPStatus.FORBIDDEN
    code = "data_policy"


def query_error(exc: DatasetQueryError) -> AppError:
    """Error de la API para una consulta no válida o que no respeta la seguridad de datos."""
    if isinstance(exc, DataPolicyError):
        return DataPolicyDeniedError(str(exc))
    return InvalidDatasetQueryError(str(exc))


class PolicyOut(BaseModel):
    """Seguridad de datos que se aplica al usuario actual."""

    row_filter: bool
    """Si se le filtran filas."""
    aggregation_required: bool
    allowed_group_by: list[str] | None
    min_group_size: int | None


class DatasetColumn(BaseModel):
    name: str
    type: ColumnType
    source_type: str | None = None
    label: str | None = None
    format: str | None = None


class SnapshotOut(BaseModel):
    id: int
    status: SnapshotStatus
    started_at: dt.datetime
    finished_at: dt.datetime | None
    duration_ms: int | None
    row_count: int | None
    size_bytes: int | None
    truncated: bool
    sql_hash: str | None
    parameters: dict[str, Any] | None
    query_version: int | None
    """Versión de la consulta con que se obtuvo."""
    trigger: str
    triggered_by: str | None
    attempt: int
    error: str | None
    retention: list[RetentionReason] = Field(
        default_factory=list,
        description="Por qué se conserva (últimos, diaria, semanal, mensual): ver la retención "
        "de la consulta. Vacío en los que no son correctos.",
    )

    @classmethod
    def of(
        cls, s: DatasetSnapshot, reasons: dict[int, set[RetentionReason]] | None = None
    ) -> SnapshotOut:
        return cls(
            id=s.id,
            status=SnapshotStatus(s.status),
            started_at=s.started_at,
            finished_at=s.finished_at,
            duration_ms=s.duration_ms,
            row_count=s.row_count,
            size_bytes=s.size_bytes,
            truncated=s.truncated,
            sql_hash=s.sql_hash,
            parameters=s.parameters,
            query_version=s.query_version,
            trigger=s.trigger_type,
            triggered_by=s.triggered_by,
            attempt=s.attempt,
            error=s.error,
            retention=sorted((reasons or {}).get(s.id, set()), key=list(RetentionReason).index),
        )


class DatasetOut(BaseModel):
    id: int
    kind: DatasetKind
    name: str
    description: str | None = None
    query_id: int | None
    table_id: int | None = None
    current_snapshot: SnapshotOut | None
    data_at: dt.datetime | None = None
    """Fecha de los datos: la del último snapshot o, en un combinado, la del más antiguo de los
    que cruza."""
    definition: CombinedDefinition | None = None
    """Solo en los datasets combinados."""
    columns: list[DatasetColumn]
    """Columnas del snapshot actual, con la etiqueta y el formato definidos en la consulta."""
    permissions: list[ObjectPermission]
    llm_allowed: bool = False
    """Si se puede analizar con el LLM (agregados o una muestra acotada)."""
    policy: PolicyOut | None = None
    """Solo en ``GET /datasets/{id}``."""


class DatasetResultOut(BaseModel):
    columns: list[DatasetColumn]
    rows: list[list[Any]]
    total: int | None
    limit: int
    offset: int
    snapshot_id: int | None
    """Snapshot leído (vacío en un dataset combinado)."""
    snapshot_finished_at: dt.datetime | None


def dataset_permissions(
    db: Session, principal: Principal, dataset: Dataset
) -> frozenset[ObjectPermission]:
    if dataset.query_id is not None:
        return object_permissions(db, principal, ObjectType.QUERY, dataset.query_id)
    if dataset.table_id is not None:
        return object_permissions(db, principal, ObjectType.TABLE, dataset.table_id)
    return object_permissions(db, principal, ObjectType.DATASET, dataset.id)


def _get(
    db: Session, principal: Principal, dataset_id: int, wanted: ObjectPermission
) -> tuple[Dataset, frozenset[ObjectPermission]]:
    dataset = db.get(Dataset, dataset_id)
    granted = dataset_permissions(db, principal, dataset) if dataset else frozenset()
    if dataset is None or not granted:
        raise NotFoundError("El dataset no existe")
    if wanted not in granted:
        raise ForbiddenError("No tienes permiso para esta operación")
    return dataset, granted


def _current(db: Session, dataset: Dataset) -> DatasetSnapshot | None:
    if dataset.current_snapshot_id is None:
        return None
    return db.get(DatasetSnapshot, dataset.current_snapshot_id)


SnapshotParam = Annotated[
    int | None,
    Query(
        description="Snapshot que se lee (uno correcto de los que se conservan, ver "
        "`GET /datasets/{id}/snapshots`). Sin él, el último.",
    ),
]


def _snapshot(db: Session, dataset: Dataset, snapshot_id: int | None) -> DatasetSnapshot:
    """El snapshot ``snapshot_id`` del dataset (correcto y con fichero) o, sin él, el actual."""
    if snapshot_id is None:
        snapshot = _current(db, dataset)
        if snapshot is None or snapshot.path is None:
            raise NoSnapshotError
        return snapshot
    snapshot = db.get(DatasetSnapshot, snapshot_id)
    if (
        snapshot is None
        or snapshot.dataset_id != dataset.id
        or snapshot.status != SnapshotStatus.SUCCESS
        or not snapshot.path
    ):
        raise NotFoundError("El resultado no existe o ya no se conserva")
    return snapshot


def _columns(dataset: Dataset, snapshot: DatasetSnapshot | None) -> list[DatasetColumn]:
    if dataset.query:
        meta = {c["name"]: c for c in dataset.query.columns}
    elif dataset.table:
        meta = {c["name"]: c for c in dataset.table.columns}
    elif dataset.system_key == AUDIT_KEY:
        meta = AUDIT_META
    else:
        meta = {}
    return [
        DatasetColumn(
            name=c["name"],
            type=c["type"],
            source_type=c.get("source_type"),
            label=meta.get(c["name"], {}).get("label"),
            format=meta.get(c["name"], {}).get("format"),
        )
        for c in (snapshot.columns or [] if snapshot else [])
    ]


class CombinedNotHistoricalError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "combined_snapshot"

    def __init__(self) -> None:
        super().__init__(
            "Un dataset combinado siempre cruza los últimos datos: no admite snapshot_id"
        )


class InvalidDefinitionError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_definition"


class ComponentMissingError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "component_missing"


@dataclass
class Resolved:
    """Lo necesario para leer un dataset: su origen, la política del usuario y sus columnas."""

    source: AnySource
    policy: DataPolicy
    columns: list[DatasetColumn]
    snapshot: DatasetSnapshot | None
    """El snapshot leído (``None`` en un combinado)."""
    finished_at: dt.datetime | None
    combined: CombinedSource | None = None


def _definition(dataset: Dataset) -> CombinedDefinition:
    return CombinedDefinition.model_validate(dataset.definition)


def _component_columns(
    definition: CombinedDefinition, metas: dict[str, list[DatasetColumn]]
) -> list[DatasetColumn]:
    """Columnas del combinado con el tipo, la etiqueta y el formato de su componente."""
    result = []
    for out in definition.columns:
        meta = next((c for c in metas.get(out.source, []) if c.name == out.column), None)
        if meta is not None:
            result.append(meta.model_copy(update={"name": out.name}))
    return result


def combined_components(
    db: Session,
    storage: Storage,
    principal: Principal | None,
    definition: CombinedDefinition,
    wanted: ObjectPermission = ObjectPermission.VIEW,
    *,
    with_policy: bool = True,
) -> tuple[CombinedSource, list[DatasetColumn], dt.datetime | None]:
    """Prepara el cruce de ``definition`` con los últimos snapshots de sus componentes.

    Con ``principal``, exige ``wanted`` sobre cada componente y (``with_policy``) aplica su
    seguridad de datos; sin él, solo lee la estructura (listados).
    """
    components: list[Component] = []
    metas: dict[str, list[DatasetColumn]] = {}
    oldest: dt.datetime | None = None
    for source in definition.sources:
        dataset = db.get(Dataset, source.dataset_id)
        if dataset is None:
            raise ComponentMissingError(f"El dataset «{source.alias}» que se cruza ya no existe")
        if dataset.kind == DatasetKind.COMBINED:
            raise InvalidDefinitionError(
                f"«{dataset.name}» ya es un dataset combinado: cruza sus datasets de origen"
            )
        policy = DataPolicy()
        if principal is not None:
            granted = dataset_permissions(db, principal, dataset)
            if wanted not in granted:
                raise ForbiddenError(
                    f"No tienes permiso sobre «{dataset.name}», uno de los datasets que cruza"
                )
            if with_policy:
                policy = data_policy(db, principal, dataset, granted)
        snapshot = _current(db, dataset)
        if snapshot is None or snapshot.path is None:
            raise NoSnapshotError
        if snapshot.finished_at and (oldest is None or snapshot.finished_at < oldest):
            oldest = snapshot.finished_at
        metas[source.alias] = _columns(dataset, snapshot)
        components.append(
            Component(
                alias=source.alias,
                dataset_id=dataset.id,
                dataset_name=dataset.name,
                source=storage.dataset(snapshot.path),
                policy=policy,
                snapshot_id=snapshot.id,
            )
        )
    combined = CombinedSource(definition, components)
    return combined, _component_columns(definition, metas), oldest


def resolve(
    db: Session,
    storage: Storage,
    principal: Principal,
    dataset: Dataset,
    granted: frozenset[ObjectPermission],
    *,
    snapshot_id: int | None = None,
    wanted: ObjectPermission = ObjectPermission.VIEW,
) -> Resolved:
    """Origen y política de ``principal`` para leer ``dataset`` (ya autorizado con ``granted``):
    su snapshot (el último o ``snapshot_id``) o, si es combinado, el cruce de sus componentes."""
    if dataset.kind != DatasetKind.COMBINED:
        snapshot = _snapshot(db, dataset, snapshot_id)
        assert snapshot.path is not None  # noqa: S101 (garantizado por _snapshot)
        return Resolved(
            source=storage.dataset(snapshot.path),
            policy=data_policy(db, principal, dataset, granted),
            columns=_columns(dataset, snapshot),
            snapshot=snapshot,
            finished_at=snapshot.finished_at,
        )
    if snapshot_id is not None:
        raise CombinedNotHistoricalError
    definition = _definition(dataset)
    try:
        combined, columns, oldest = combined_components(db, storage, principal, definition, wanted)
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
    policies = [c.policy for c in combined.components]
    return Resolved(
        source=combined,
        policy=combined_policy(definition, policies),
        columns=columns,
        snapshot=None,
        finished_at=oldest,
        combined=combined,
    )


def _out(
    db: Session,
    settings: Settings,
    dataset: Dataset,
    permissions: frozenset[ObjectPermission],
    storage: Storage | None = None,
) -> DatasetOut:
    snapshot = _current(db, dataset)
    columns = _columns(dataset, snapshot)
    data_at = snapshot.finished_at if snapshot else None
    definition = None
    if dataset.kind == DatasetKind.COMBINED:
        definition = _definition(dataset)
        columns = []
        if storage is not None:
            try:
                _, columns, data_at = combined_components(db, storage, None, definition)
            except (AppError, DatasetQueryError):
                columns, data_at = [], None  # un componente sin datos o que ya no existe
    return DatasetOut(
        id=dataset.id,
        kind=DatasetKind(dataset.kind),
        name=dataset.name,
        description=dataset.description,
        query_id=dataset.query_id,
        table_id=dataset.table_id,
        current_snapshot=SnapshotOut.of(snapshot) if snapshot else None,
        data_at=data_at,
        definition=definition,
        columns=columns,
        permissions=sorted(permissions, key=list(ObjectPermission).index),
        llm_allowed=dataset.kind != DatasetKind.COMBINED
        and dataset.llm_allowed_with(settings.llm.limits().datasets_allowed_by_default),
    )


@router.get("", response_model=list[DatasetOut], summary="Listar datasets")
def list_datasets(
    request: Request, db: SessionDep, settings: SettingsDep, principal: DataReader
) -> list[DatasetOut]:
    stmt = select(Dataset).order_by(Dataset.name)
    query_ids = accessible_object_ids(db, principal, ObjectType.QUERY, ObjectPermission.VIEW)
    table_ids = accessible_object_ids(db, principal, ObjectType.TABLE, ObjectPermission.VIEW)
    dataset_ids = accessible_object_ids(db, principal, ObjectType.DATASET, ObjectPermission.VIEW)
    datasets = list(db.scalars(stmt))
    visible: dict[int, bool] = {}
    for dataset in datasets:
        if dataset.query_id is not None:
            visible[dataset.id] = query_ids is None or dataset.query_id in query_ids
        elif dataset.table_id is not None:
            visible[dataset.id] = table_ids is None or dataset.table_id in table_ids
    for dataset in datasets:
        if dataset.kind == DatasetKind.COMBINED:
            # Un combinado se ve si está compartido y se ven todos los datasets que cruza.
            visible[dataset.id] = (dataset_ids is None or dataset.id in dataset_ids) and all(
                visible.get(i, False) for i in _definition(dataset).dataset_ids()
            )
    return [
        _out(
            db,
            settings,
            dataset,
            dataset_permissions(db, principal, dataset),
            request.app.state.storage,
        )
        for dataset in datasets
        if visible.get(dataset.id)
    ]


@router.get("/{dataset_id}", response_model=DatasetOut, summary="Obtener un dataset")
def get_dataset(
    request: Request, dataset_id: int, db: SessionDep, settings: SettingsDep, principal: DataReader
) -> DatasetOut:
    dataset, granted = _get(db, principal, dataset_id, ObjectPermission.VIEW)
    storage: Storage = request.app.state.storage
    out = _out(db, settings, dataset, granted, storage)
    if dataset.kind == DatasetKind.COMBINED:
        try:
            policy = resolve(db, storage, principal, dataset, granted).policy
        except AppError:
            policy = DataPolicy()  # sin datos o sin permiso en un componente: lo dirá al leer
    else:
        policy = data_policy(db, principal, dataset, granted)
    out.policy = PolicyOut(
        row_filter=policy.row_filter is not None,
        aggregation_required=policy.require_aggregation,
        allowed_group_by=sorted(policy.allowed_group_by)
        if policy.allowed_group_by is not None
        else None,
        min_group_size=policy.min_group_size,
    )
    return out


@router.get(
    "/{dataset_id}/snapshots",
    response_model=list[SnapshotOut],
    summary="Snapshots de un dataset",
    description="Los más recientes primero (también los fallidos y en curso).",
)
def list_snapshots(
    dataset_id: int,
    db: SessionDep,
    settings: SettingsDep,
    principal: DataReader,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SnapshotOut]:
    dataset, _ = _get(db, principal, dataset_id, ObjectPermission.VIEW)
    snapshots = db.scalars(
        select(DatasetSnapshot)
        .where(DatasetSnapshot.dataset_id == dataset.id)
        .order_by(DatasetSnapshot.started_at.desc(), DatasetSnapshot.id.desc())
        .limit(limit)
    )
    reasons = dataset_retention(db, dataset, settings.datasets, settings.worker.timezone)
    return [SnapshotOut.of(s, reasons) for s in snapshots]


@router.post(
    "/{dataset_id}/query",
    response_model=DatasetResultOut,
    summary="Consultar los datos de un dataset",
    description="Filtros, agrupación, agregaciones, orden y paginación sobre el último snapshot "
    "(o el indicado en `snapshot_id`). Todos los valores se enlazan como parámetros.",
    responses={
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
def query_dataset(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    dataset_id: int,
    body: DatasetQuery,
    db: SessionDep,
    settings: SettingsDep,
    principal: DataReader,
    snapshot_id: SnapshotParam = None,
) -> DatasetResultOut:
    dataset, granted = _get(db, principal, dataset_id, ObjectPermission.VIEW)
    storage: Storage = request.app.state.storage
    resolved = resolve(db, storage, principal, dataset, granted, snapshot_id=snapshot_id)
    try:
        result = run(resolved.source, body, settings.datasets, resolved.policy)
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
    meta = {c.name: c for c in resolved.columns}
    return DatasetResultOut(
        columns=[
            meta[name].model_copy(update={"type": type_})
            if name in meta
            else DatasetColumn(name=name, type=type_)
            for name, type_ in result.columns
        ],
        rows=result.rows,
        total=result.total,
        limit=result.limit,
        offset=result.offset,
        snapshot_id=resolved.snapshot.id if resolved.snapshot else None,
        snapshot_finished_at=resolved.finished_at,
    )


# --- Datasets combinados --------------------------------------------------------------------------


class CombinedIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    definition: CombinedDefinition


class CombinedPreviewIn(BaseModel):
    definition: CombinedDefinition
    limit: int = Field(default=100, ge=1, le=1000)


def _check_definition(
    db: Session,
    storage: Storage,
    settings: Settings,
    principal: Principal,
    definition: CombinedDefinition,
) -> CombinedSource:
    """Comprueba que los componentes existen, que el usuario los puede ver, que tienen datos y
    que las columnas y el cruce son válidos (con su seguridad de datos)."""
    try:
        combined, _, _ = combined_components(db, storage, principal, definition)
        run(combined, DatasetQuery(limit=1), settings.datasets)
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
    return combined


def _get_combined(db: Session, principal: Principal, dataset_id: int) -> Dataset:
    dataset, _ = _get(db, principal, dataset_id, ObjectPermission.EDIT)
    if dataset.kind != DatasetKind.COMBINED:
        raise ForbiddenError("Solo se modifican así los datasets combinados")
    return dataset


@router.post(
    "/preview",
    response_model=DatasetResultOut,
    summary="Vista previa de un dataset combinado",
    description="Cruza los datasets de la definición (sin guardarla) con la seguridad de datos "
    "del usuario y devuelve las primeras filas.",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def preview_combined(
    request: Request,
    body: CombinedPreviewIn,
    db: SessionDep,
    settings: SettingsDep,
    principal: CombinedCreator,
) -> DatasetResultOut:
    storage: Storage = request.app.state.storage
    try:
        combined, columns, oldest = combined_components(db, storage, principal, body.definition)
        policy = combined_policy(body.definition, [c.policy for c in combined.components])
        result = run(
            combined, DatasetQuery(limit=body.limit, with_total=True), settings.datasets, policy
        )
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
    meta = {c.name: c for c in columns}
    return DatasetResultOut(
        columns=[
            meta[n].model_copy(update={"type": t}) if n in meta else DatasetColumn(name=n, type=t)
            for n, t in result.columns
        ],
        rows=result.rows,
        total=result.total,
        limit=result.limit,
        offset=result.offset,
        snapshot_id=None,
        snapshot_finished_at=oldest,
    )


@router.post(
    "",
    response_model=DatasetOut,
    status_code=HTTPStatus.CREATED,
    summary="Crear un dataset combinado",
    description="Cruce de datasets de consultas o tablas internas. Exige `queries.create` y "
    "permiso de lectura sobre cada dataset que cruza, que deben tener datos.",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def create_combined(  # noqa: PLR0917 (petición, cuerpo y dependencias)
    request: Request,
    body: CombinedIn,
    db: SessionDep,
    settings: SettingsDep,
    principal: CombinedCreator,
    audit: AuditDep,
) -> DatasetOut:
    storage: Storage = request.app.state.storage
    _check_definition(db, storage, settings, principal, body.definition)
    dataset = Dataset(
        kind=DatasetKind.COMBINED,
        name=body.name.strip(),
        description=body.description,
        definition=body.definition.model_dump(mode="json"),
        owner_id=principal.user.id,
    )
    db.add(dataset)
    db.flush()
    audit(
        AuditAction.DATASET_CREATE,
        principal.user,
        object_type=AuditObjectType.DATASET,
        object_id=dataset.id,
        object_name=dataset.name,
        detail={"datasets": body.definition.dataset_ids()},
    )
    granted = dataset_permissions(db, principal, dataset)
    return _out(db, settings, dataset, granted, storage)


@router.put(
    "/{dataset_id}",
    response_model=DatasetOut,
    summary="Modificar un dataset combinado",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def update_combined(  # noqa: PLR0917 (petición, ruta, cuerpo y dependencias)
    request: Request,
    dataset_id: int,
    body: CombinedIn,
    db: SessionDep,
    settings: SettingsDep,
    principal: DataReader,
    audit: AuditDep,
) -> DatasetOut:
    dataset = _get_combined(db, principal, dataset_id)
    storage: Storage = request.app.state.storage
    _check_definition(db, storage, settings, principal, body.definition)
    dataset.name = body.name.strip()
    dataset.description = body.description
    dataset.definition = body.definition.model_dump(mode="json")
    db.flush()
    audit(
        AuditAction.DATASET_UPDATE,
        principal.user,
        object_type=AuditObjectType.DATASET,
        object_id=dataset.id,
        object_name=dataset.name,
        detail={"datasets": body.definition.dataset_ids()},
    )
    return _out(db, settings, dataset, dataset_permissions(db, principal, dataset), storage)


@router.delete(
    "/{dataset_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Borrar un dataset combinado",
    description="Solo los combinados (los demás se borran con su consulta o tabla). Se borran "
    "también los permisos de los roles sobre él.",
)
def delete_combined(
    dataset_id: int, db: SessionDep, principal: DataReader, audit: AuditDep
) -> None:
    dataset = _get_combined(db, principal, dataset_id)
    audit(
        AuditAction.DATASET_DELETE,
        principal.user,
        object_type=AuditObjectType.DATASET,
        object_id=dataset.id,
        object_name=dataset.name,
    )
    delete_object_grants(db, ObjectType.DATASET, dataset.id)
    db.delete(dataset)
