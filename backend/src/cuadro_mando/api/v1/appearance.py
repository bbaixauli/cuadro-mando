"""Apariencia de la aplicación (#96): lectura pública y administración."""

from __future__ import annotations

import base64
import binascii
import hashlib
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, File, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from cuadro_mando import appearance as ap
from cuadro_mando.api.deps import SessionDep
from cuadro_mando.api.errors import AppError, NotFoundError
from cuadro_mando.audit import AuditAction, AuditDep
from cuadro_mando.auth.deps import require
from cuadro_mando.auth.permissions import Permission, Principal

router = APIRouter(prefix="/appearance", tags=["apariencia"])

AppearanceAdmin = Annotated[Principal, require(Permission.APPEARANCE_MANAGE)]

# La imagen se sirve tal cual: el SVG no puede ejecutar nada aunque se abra directamente.
_IMAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-cache",
}


class ContrastError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "insufficient_contrast"


class InvalidImageError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_image"


class AppearanceOut(ap.Appearance):
    images: dict[ap.ImageKind, str | None] = Field(
        description="Huella SHA-256 de cada imagen (para la caché), o null si no hay."
    )


class ImageData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_type: str = Field(description="Informativo: el tipo real se deduce del contenido.")
    data: str = Field(description="Contenido en base64.")


class AppearanceExport(ap.Appearance):
    """Configuración con sus imágenes, para copiarla a otra instalación."""

    images: dict[ap.ImageKind, ImageData | None] | None = Field(
        default=None,
        description="Imágenes que se cambian (null: se quita). Sin la clave, no se tocan.",
    )


def _out(db: SessionDep, appearance: ap.Appearance | None = None) -> AppearanceOut:
    current = appearance or ap.load(db)
    return AppearanceOut(**current.model_dump(), images=ap.image_hashes(db))


def _check_contrast(appearance: ap.Appearance) -> None:
    problems = ap.contrast_problems(appearance)
    if problems:
        raise ContrastError(
            "Algunos colores no tienen el contraste mínimo de WCAG 2.1 AA",
            detail=[p.as_dict() for p in problems],
        )


def _image(kind: ap.ImageKind, data: bytes) -> ap.Image:
    try:
        return ap.Image.validate(kind, data)
    except ap.InvalidImageError as exc:
        raise InvalidImageError(str(exc), detail={"kind": kind}) from exc


def _settings(body: ap.Appearance) -> ap.Appearance:
    return ap.Appearance.model_validate(body.model_dump(include=set(ap.Appearance.model_fields)))


@router.get(
    "",
    response_model=AppearanceOut,
    summary="Apariencia de la aplicación",
    description=(
        "Pública (la necesita la pantalla de acceso). Devuelve `ETag`: con `If-None-Match` "
        "responde 304 si no ha cambiado."
    ),
)
def get_appearance(
    request: Request, response: Response, db: SessionDep
) -> AppearanceOut | Response:
    out = _out(db)
    etag = '"' + hashlib.sha256(out.model_dump_json(by_alias=True).encode()).hexdigest()[:32] + '"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=HTTPStatus.NOT_MODIFIED, headers={"ETag": etag})
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "no-cache"
    return out


@router.get(
    "/images/{kind}",
    summary="Imagen de la apariencia",
    description="Pública. Logo para fondo claro, logo en negativo o favicon.",
    responses={200: {"content": {"image/svg+xml": {}, "image/png": {}, "image/webp": {}}}},
)
def get_image(kind: ap.ImageKind, request: Request, db: SessionDep) -> Response:
    image = ap.load_image(db, kind)
    if image is None:
        raise NotFoundError("No hay imagen", detail={"kind": kind})
    etag = f'"{image.sha256[:32]}"'
    headers = {**_IMAGE_HEADERS, "ETag": etag}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=HTTPStatus.NOT_MODIFIED, headers=headers)
    return Response(image.data, media_type=image.content_type, headers=headers)


@router.put(
    "",
    response_model=AppearanceOut,
    summary="Guardar la apariencia",
    description=(
        "Sustituye la configuración (los campos que faltan toman su valor por defecto). Rechaza "
        "con 422 `insufficient_contrast` los colores sin el contraste de WCAG 2.1 AA, con la "
        "lista de pares en `detail`."
    ),
)
def put_appearance(
    body: ap.Appearance, db: SessionDep, actor: AppearanceAdmin, audit: AuditDep
) -> AppearanceOut:
    _check_contrast(body)
    before = ap.load(db)
    ap.save(db, body)
    audit(
        AuditAction.APPEARANCE_UPDATE,
        actor.user,
        detail={"changed": ap.changed_fields(before, body)},
    )
    db.flush()
    return _out(db, body)


@router.delete(
    "",
    response_model=AppearanceOut,
    summary="Restaurar la apariencia por defecto",
    description="Vuelve a los valores por defecto. Las imágenes se conservan.",
)
def reset_appearance(db: SessionDep, actor: AppearanceAdmin, audit: AuditDep) -> AppearanceOut:
    ap.reset(db)
    audit(AuditAction.APPEARANCE_RESET, actor.user)
    db.flush()
    return _out(db, ap.Appearance())


@router.put(
    "/images/{kind}",
    response_model=AppearanceOut,
    summary="Cambiar una imagen",
    description=(
        f"SVG, PNG o WebP (el favicon, SVG o PNG) de hasta {ap.MAX_IMAGE_BYTES // 1024} KB. El "
        "tipo se deduce del contenido. Un SVG con scripts o manejadores de eventos se rechaza."
    ),
)
async def put_image(
    kind: ap.ImageKind,
    file: Annotated[UploadFile, File(description="La imagen.")],
    db: SessionDep,
    actor: AppearanceAdmin,
    audit: AuditDep,
) -> AppearanceOut:
    data = await file.read(ap.MAX_IMAGE_BYTES + 1)
    image = _image(kind, data)
    ap.save_image(db, kind, image)
    audit(
        AuditAction.APPEARANCE_IMAGE_UPDATE,
        actor.user,
        detail={"kind": kind, "content_type": image.content_type, "bytes": len(data)},
    )
    db.flush()
    return _out(db)


@router.delete("/images/{kind}", response_model=AppearanceOut, summary="Quitar una imagen")
def delete_image(
    kind: ap.ImageKind, db: SessionDep, actor: AppearanceAdmin, audit: AuditDep
) -> AppearanceOut:
    if ap.delete_image(db, kind):
        audit(AuditAction.APPEARANCE_IMAGE_DELETE, actor.user, detail={"kind": kind})
        db.flush()
    return _out(db)


@router.get(
    "/export",
    response_model=AppearanceExport,
    summary="Exportar la apariencia",
    description="La configuración y sus imágenes, en un JSON que se importa en otra instalación.",
)
def export_appearance(db: SessionDep, _: AppearanceAdmin) -> AppearanceExport:
    images: dict[ap.ImageKind, ImageData | None] = {}
    for kind in ap.ImageKind:
        image = ap.load_image(db, kind)
        images[kind] = (
            ImageData(content_type=image.content_type, data=base64.b64encode(image.data).decode())
            if image
            else None
        )
    return AppearanceExport(**ap.load(db).model_dump(), images=images)


@router.post(
    "/import",
    response_model=AppearanceOut,
    summary="Importar la apariencia",
    description=(
        "El JSON de `export` o solo la configuración (sin `images`, las imágenes no cambian). Se "
        "valida todo antes de guardar nada: contraste e imágenes."
    ),
)
def import_appearance(
    body: AppearanceExport, db: SessionDep, actor: AppearanceAdmin, audit: AuditDep
) -> AppearanceOut:
    settings = _settings(body)
    _check_contrast(settings)
    images: dict[ap.ImageKind, ap.Image | None] = {}
    for kind, value in (body.images or {}).items():
        if value is None:
            images[kind] = None
            continue
        try:
            data = base64.b64decode(value.data, validate=True)
        except binascii.Error as exc:
            raise InvalidImageError("La imagen no está en base64", detail={"kind": kind}) from exc
        images[kind] = _image(kind, data)

    before = ap.load(db)
    ap.save(db, settings)
    for kind, image in images.items():
        if image is None:
            ap.delete_image(db, kind)
        else:
            ap.save_image(db, kind, image)
    audit(
        AuditAction.APPEARANCE_IMPORT,
        actor.user,
        detail={"changed": ap.changed_fields(before, settings), "images": sorted(images)},
    )
    db.flush()
    return _out(db, settings)
