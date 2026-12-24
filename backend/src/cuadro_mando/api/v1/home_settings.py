"""Bienvenida y destacados de la página de inicio (#121), en *Administración → Apariencia*.

Los configura quien tiene ``appearance.manage``. No forman parte de la apariencia pública ni de su
exportación: el texto puede ser interno y los destacados apuntan a objetos de esta instalación.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando import home as hm
from cuadro_mando.api.deps import SessionDep
from cuadro_mando.api.errors import AppError, ErrorResponse
from cuadro_mando.api.v1.favorites import FavoriteType
from cuadro_mando.audit import AuditAction, AuditDep
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import ObjectType, Permission, Principal
from cuadro_mando.db.models import (
    Dashboard,
    Dataset,
    DatasetKind,
    InternalTable,
    Role,
    SavedQuery,
)

router = APIRouter(
    prefix="/home-settings",
    tags=["inicio"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)

HomeAdmin = Annotated[Principal, require(Permission.APPEARANCE_MANAGE)]


class InvalidRequestError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY


_MODELS: dict[ObjectType, Any] = {
    ObjectType.DASHBOARD: Dashboard,
    ObjectType.QUERY: SavedQuery,
    ObjectType.TABLE: InternalTable,
    ObjectType.DATASET: Dataset,
}


class FeaturedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    object_type: FavoriteType
    object_id: int
    role_ids: list[int] = Field(default=[], description="Vacía: para todos.")


class FeaturedOut(FeaturedIn):
    name: str
    roles_without_access: list[int] = Field(
        description="Roles elegidos que no tienen ningún permiso sobre el objeto: no lo verán."
    )
    unpublished: bool = Field(description="Cuadro sin publicar: solo lo verá quien lo edita.")


class HomeSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    welcome: hm.Welcome = hm.Welcome()
    featured: list[FeaturedIn] = Field(default=[], max_length=hm.MAX_FEATURED)


class RoleRef(BaseModel):
    id: int
    name: str


class HomeSettingsOut(BaseModel):
    welcome: hm.Welcome
    featured: list[FeaturedOut]
    roles: list[RoleRef] = Field(description="Todos los roles, para elegir a quién destacar.")


def _names(db: Session, items: list[hm.Featured]) -> dict[tuple[ObjectType, int], Any]:
    found: dict[tuple[ObjectType, int], Any] = {}
    for object_type, model in _MODELS.items():
        ids = [i.object_id for i in items if i.object_type == object_type]
        if not ids:
            continue
        stmt = select(model).where(model.id.in_(ids))
        if object_type == ObjectType.DATASET:
            stmt = stmt.where(Dataset.kind == DatasetKind.COMBINED)
        found.update({(object_type, row.id): row for row in db.scalars(stmt)})
    return found


def _out(db: Session) -> HomeSettingsOut:
    items = hm.load_featured(db)
    rows = _names(db, items)
    featured = []
    for item in items:
        row = rows.get((item.object_type, item.object_id))
        if row is None:  # no debería pasar: se borran con el objeto
            continue
        featured.append(
            FeaturedOut(
                object_type=item.object_type.value,
                object_id=item.object_id,
                role_ids=item.role_ids,
                name=row.name,
                roles_without_access=hm.roles_without_access(db, item),
                unpublished=item.object_type == ObjectType.DASHBOARD and row.published_spec is None,
            )
        )
    roles = [RoleRef(id=r.id, name=r.name) for r in db.scalars(select(Role).order_by(Role.name))]
    return HomeSettingsOut(welcome=hm.load_welcome(db), featured=featured, roles=roles)


@router.get(
    "",
    response_model=HomeSettingsOut,
    summary="Bienvenida y destacados del inicio",
)
def get_home_settings(db: SessionDep, _: HomeAdmin) -> HomeSettingsOut:
    return _out(db)


@router.put(
    "",
    response_model=HomeSettingsOut,
    summary="Guardar la bienvenida y los destacados",
    description="Sustituye todo. Los destacados, en el orden en que se muestran. 422 si un "
    "objeto o un rol no existe (de los datasets, solo los combinados).",
    responses={422: {"model": ErrorResponse}},
)
def put_home_settings(
    body: HomeSettingsIn, db: SessionDep, actor: HomeAdmin, audit: AuditDep
) -> HomeSettingsOut:
    items = [hm.Featured(ObjectType(f.object_type), f.object_id, f.role_ids) for f in body.featured]
    keys = [(i.object_type, i.object_id) for i in items]
    if len(set(keys)) != len(keys):
        raise InvalidRequestError("Un objeto está destacado dos veces", code="duplicate_featured")
    missing = [f"{t}:{i}" for t, i in keys if (t, i) not in _names(db, items)]
    if missing:
        raise InvalidRequestError(
            "Algún objeto destacado no existe", code="featured_not_found", detail=missing
        )
    role_ids = {r for i in items for r in i.role_ids}
    known = set(db.scalars(select(Role.id).where(Role.id.in_(role_ids)))) if role_ids else set()
    if role_ids - known:
        raise InvalidRequestError(
            "Algún rol no existe", code="role_not_found", detail=sorted(role_ids - known)
        )
    hm.save_welcome(db, body.welcome)
    hm.save_featured(db, items)
    audit(
        AuditAction.APPEARANCE_UPDATE,
        actor.user,
        detail={
            "section": "home",
            "welcome": not body.welcome.empty,
            "links": len(body.welcome.links),
            "featured": [f"{t}:{i}" for t, i in keys],
        },
    )
    db.flush()
    return _out(db)
