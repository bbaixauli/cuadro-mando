"""Descargas públicas, sin iniciar sesión: los enlaces de los ficheros grandes de los envíos (#100).

Quien tenga el enlace puede descargar el fichero hasta que caduca o se revoca. Cada descarga queda
en la auditoría (``delivery.download``, con la IP).
"""

from __future__ import annotations

from collections.abc import Iterator
from http import HTTPStatus
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Path, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, sessionmaker

from cuadro_mando.api.errors import AppError, ErrorResponse, NotFoundError
from cuadro_mando.audit import AuditAction, AuditContext, AuditObjectType, AuditResult, record
from cuadro_mando.datasets.export import ExportFormat
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.deliveries import links
from cuadro_mando.deliveries.service import ZIP_MEDIA_TYPE

router = APIRouter(prefix="/public", tags=["público"])

READ_CHUNK = 1024 * 1024


class LinkExpiredError(AppError):
    status_code = HTTPStatus.GONE
    code = "link_expired"


def _media_type(name: str) -> str:
    extension = name.rsplit(".", 1)[-1].lower()
    if extension == "zip":
        return ZIP_MEDIA_TYPE
    try:
        return ExportFormat(extension).media_type
    except ValueError:
        return "application/octet-stream"


def _disposition(name: str) -> str:
    ascii_name = name.encode("ascii", "replace").decode().replace('"', "")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


@router.get(
    "/files/{token}",
    summary="Descargar el fichero de un enlace público",
    description="Sin iniciar sesión. 404 si el enlace no existe; 410 si ha caducado o se ha "
    "revocado.",
    response_class=StreamingResponse,
    responses={404: {"model": ErrorResponse}, 410: {"model": ErrorResponse}},
)
def download_public_file(
    request: Request, token: Annotated[str, Path(max_length=100)]
) -> StreamingResponse:
    # Sesión propia: la descarga fallida (enlace caducado) también queda en la auditoría.
    factory: sessionmaker[Session] = request.app.state.session_factory
    context = AuditContext.of(request)
    with factory() as db:
        run = links.find(db, token)
        if run is None:
            raise NotFoundError("El enlace no existe")
        delivery = run.delivery
        live = links.is_live(run) and run.link_path is not None
        if live:
            run.link_downloads += 1
        record(
            db,
            AuditAction.DELIVERY_DOWNLOAD,
            context,
            result=AuditResult.SUCCESS if live else AuditResult.FAILURE,
            object_type=AuditObjectType.QUERY,
            object_id=delivery.query_id,
            object_name=delivery.query.name,
            detail={
                "delivery_id": delivery.id,
                "run_id": run.id,
                "file": run.file_name,
                "downloads": run.link_downloads,
                "error": None if live else "expired",
            },
        )
        path, name = run.link_path, run.file_name
        db.commit()
    if not live or path is None:
        raise LinkExpiredError("El enlace ha caducado o se ha revocado")
    storage: Storage = request.app.state.storage
    source = storage.open_input(path)

    def chunks() -> Iterator[bytes]:
        try:
            while chunk := source.read(READ_CHUNK):
                yield chunk
        finally:
            source.close()

    name = name or path.rsplit("/", 1)[-1]
    return StreamingResponse(
        chunks(),
        media_type=_media_type(name),
        headers={
            "Content-Disposition": _disposition(name),
            "Cache-Control": "no-store",
            "X-Robots-Tag": "noindex",
        },
    )
