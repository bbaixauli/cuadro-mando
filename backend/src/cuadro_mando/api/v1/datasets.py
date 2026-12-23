"""Datasets: metadatos, snapshots y consultas sobre los datos materializados.

Los datasets de una consulta tienen los permisos de la consulta (``view`` para leer los datos).
Las consultas se ejecutan con DuckDB sobre el último snapshot correcto, nunca contra la fuente.
"""

from __future__ import annotations

import datetime as dt
from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.api.deps import SessionDep, SettingsDep
from cuadro_mando.api.errors import AppError, ErrorResponse, ForbiddenError, NotFoundError
from cuadro_mando.auth.authz import accessible_object_ids, object_permissions
from cuadro_mando.auth.deps import require_scope
from cuadro_mando.auth.permissions import ObjectPermission, ObjectType, Principal
from cuadro_mando.auth.tokens import TokenScope
from cuadro_mando.config import Settings
from cuadro_mando.datasets.query import DataPolicyError, DatasetQuery, DatasetQueryError, run
from cuadro_mando.datasets.retention import RetentionReason
from cuadro_mando.datasets.security import data_policy
from cuadro_mando.datasets.snapshots import dataset_retention
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.datasets.system import AUDIT_KEY, AUDIT_META
from cuadro_mando.db.models import Dataset, DatasetKind, DatasetSnapshot, SnapshotStatus
from cuadro_mando.queries.params import ColumnType

DataReader = Annotated[Principal, require_scope(TokenScope.READ)]
"""Usuario de la sesión web o de un token de API con ámbito ``read``."""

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
    query_id: int | None
    table_id: int | None = None
    current_snapshot: SnapshotOut | None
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
    snapshot_id: int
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


def _out(
    db: Session,
    settings: Settings,
    dataset: Dataset,
    permissions: frozenset[ObjectPermission],
) -> DatasetOut:
    snapshot = _current(db, dataset)
    return DatasetOut(
        id=dataset.id,
        kind=DatasetKind(dataset.kind),
        name=dataset.name,
        query_id=dataset.query_id,
        table_id=dataset.table_id,
        current_snapshot=SnapshotOut.of(snapshot) if snapshot else None,
        columns=_columns(dataset, snapshot),
        permissions=sorted(permissions, key=list(ObjectPermission).index),
        llm_allowed=dataset.llm_allowed_with(settings.llm.limits().datasets_allowed_by_default),
    )


@router.get("", response_model=list[DatasetOut], summary="Listar datasets")
def list_datasets(db: SessionDep, settings: SettingsDep, principal: DataReader) -> list[DatasetOut]:
    stmt = select(Dataset).order_by(Dataset.name)
    query_ids = accessible_object_ids(db, principal, ObjectType.QUERY, ObjectPermission.VIEW)
    table_ids = accessible_object_ids(db, principal, ObjectType.TABLE, ObjectPermission.VIEW)
    dataset_ids = accessible_object_ids(db, principal, ObjectType.DATASET, ObjectPermission.VIEW)
    result = []
    for dataset in db.scalars(stmt):
        if dataset.query_id is not None:
            visible = query_ids is None or dataset.query_id in query_ids
        elif dataset.table_id is not None:
            visible = table_ids is None or dataset.table_id in table_ids
        else:
            visible = dataset_ids is None or dataset.id in dataset_ids
        if visible:
            result.append(_out(db, settings, dataset, dataset_permissions(db, principal, dataset)))
    return result


@router.get("/{dataset_id}", response_model=DatasetOut, summary="Obtener un dataset")
def get_dataset(
    dataset_id: int, db: SessionDep, settings: SettingsDep, principal: DataReader
) -> DatasetOut:
    dataset, granted = _get(db, principal, dataset_id, ObjectPermission.VIEW)
    policy = data_policy(db, principal, dataset, granted)
    out = _out(db, settings, dataset, granted)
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
    snapshot = _snapshot(db, dataset, snapshot_id)
    assert snapshot.path is not None  # noqa: S101 (garantizado por _snapshot)
    storage: Storage = request.app.state.storage
    policy = data_policy(db, principal, dataset, granted)
    try:
        result = run(storage.dataset(snapshot.path), body, settings.datasets, policy)
    except DatasetQueryError as exc:
        raise query_error(exc) from exc
    meta = {c.name: c for c in _columns(dataset, snapshot)}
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
        snapshot_id=snapshot.id,
        snapshot_finished_at=snapshot.finished_at,
    )
