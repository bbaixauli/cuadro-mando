"""Enlaces públicos de descarga de los ficheros que no caben en un correo (#100).

El token es aleatorio (256 bits) y solo va en el correo; en la BBDD se guarda su huella
(SHA-256), como los tokens de API. El fichero queda en el almacenamiento hasta que caduca o se
revoca el enlace.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import posixpath
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from cuadro_mando.datasets.exporting import COPY_CHUNK
from cuadro_mando.datasets.storage import Storage
from cuadro_mando.db.models import DeliveryRun
from cuadro_mando.db.types import utcnow

URL_PATH = "/api/v1/public/files/"
PREFIX = "deliveries"


@dataclass(frozen=True, slots=True)
class Link:
    token: str
    expires_at: dt.datetime


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def copy_to(storage: Storage, source: Path, path: str) -> None:
    """Copia un fichero local al almacenamiento (escritura atómica donde se pueda)."""
    temp = storage.temp_path(path)
    sink = storage.open_output(temp)
    try:
        with source.open("rb") as f:
            shutil.copyfileobj(f, sink, COPY_CHUNK)
        sink.close()
        storage.commit(temp, path)
    except BaseException:
        sink.close()
        storage.delete(temp)
        raise


def publish(storage: Storage, run: DeliveryRun, source: Path, name: str, days: int) -> Link:
    """Guarda el fichero y crea el enlace de la entrega (sustituye el de un intento anterior)."""
    revoke(storage, run)
    path = posixpath.join(PREFIX, str(run.id), name)
    copy_to(storage, source, path)
    token = secrets.token_urlsafe(32)
    run.link_hash = token_hash(token)
    run.link_path = path
    run.link_expires_at = utcnow() + dt.timedelta(days=days)
    return Link(token, run.link_expires_at)


def revoke(storage: Storage, run: DeliveryRun) -> bool:
    """Borra el fichero del enlace; la huella se conserva para responder «caducado»."""
    if run.link_path is None:
        return False
    storage.delete(run.link_path)
    run.link_path = None
    return True


def find(db: Session, token: str) -> DeliveryRun | None:
    """Entrega del enlace (vigente o no), por la huella del token."""
    if not token or len(token) > 100:  # noqa: PLR2004
        return None
    return db.scalars(select(DeliveryRun).where(DeliveryRun.link_hash == token_hash(token))).first()


def is_live(run: DeliveryRun) -> bool:
    return (
        run.link_path is not None
        and run.link_expires_at is not None
        and run.link_expires_at > utcnow()
    )


def purge_expired(db: Session, storage: Storage) -> int:
    """Borra los ficheros de los enlaces caducados."""
    expired = list(
        db.scalars(
            select(DeliveryRun).where(
                DeliveryRun.link_path.is_not(None), DeliveryRun.link_expires_at < utcnow()
            )
        )
    )
    for run in expired:
        revoke(storage, run)
    return len(expired)
