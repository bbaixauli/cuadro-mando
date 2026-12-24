"""Favoritos del usuario: cuadros, consultas, tablas internas y datos combinados (#121).

Cada usuario marca los suyos; basta con poder ver el objeto. Solo se listan los que puede ver
ahora. No se audita: es una preferencia personal, como el idioma.
"""

from __future__ import annotations

import datetime as dt
from http import HTTPStatus
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel

from cuadro_mando.api.deps import SessionDep
from cuadro_mando.api.errors import ErrorResponse, NotFoundError
from cuadro_mando.auth.deps import CurrentPrincipal
from cuadro_mando.auth.permissions import ObjectType
from cuadro_mando.favorites import (
    Favorite,
    add_favorite,
    list_favorites,
    remove_favorite,
    visible_objects,
)

router = APIRouter(
    prefix="/favorites",
    tags=["favoritos"],
    responses={401: {"model": ErrorResponse}},
)

FavoriteType = Literal["dashboard", "query", "table", "dataset"]
"""``dataset``: solo los datos combinados."""


class FavoriteOut(BaseModel):
    object_type: FavoriteType
    object_id: int
    name: str
    description: str | None
    created_at: dt.datetime
    """Cuándo se marcó."""


@router.get(
    "",
    response_model=list[FavoriteOut],
    summary="Listar mis favoritos",
    description="Los que el usuario puede ver ahora, por tipo (cuadros, consultas, tablas y datos "
    "combinados) y nombre.",
)
def get_favorites(db: SessionDep, principal: CurrentPrincipal) -> list[FavoriteOut]:
    return [favorite_out(f) for f in list_favorites(db, principal)]


def favorite_out(favorite: Favorite) -> FavoriteOut:
    obj = favorite.object
    return FavoriteOut(
        object_type=obj.object_type.value,
        object_id=obj.object_id,
        name=obj.name,
        description=obj.description,
        created_at=favorite.created_at,
    )


@router.put(
    "/{object_type}/{object_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Marcar como favorito",
    description="Si ya lo era, no cambia nada. 404 si el objeto no existe o el usuario no lo ve.",
    responses={404: {"model": ErrorResponse}},
)
def put_favorite(
    object_type: FavoriteType, object_id: int, db: SessionDep, principal: CurrentPrincipal
) -> Response:
    kind = ObjectType(object_type)
    if object_id not in visible_objects(db, principal, kind, [object_id]):
        raise NotFoundError("El objeto no existe")
    add_favorite(db, principal.user.id, kind, object_id)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.delete(
    "/{object_type}/{object_id}",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Quitar de favoritos",
    description="Si no lo era, no cambia nada.",
)
def delete_favorite(
    object_type: FavoriteType, object_id: int, db: SessionDep, principal: CurrentPrincipal
) -> Response:
    remove_favorite(db, principal.user.id, ObjectType(object_type), object_id)
    return Response(status_code=HTTPStatus.NO_CONTENT)
