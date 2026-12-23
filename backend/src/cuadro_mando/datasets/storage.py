"""Almacenamiento de los ficheros de los datasets: directorio local o S3 compatible.

Se usa el sistema de ficheros de ``pyarrow`` en ambos casos, de modo que DuckDB lee los Parquet a
través de Arrow sin necesitar sus extensiones (``httpfs`` se descarga de Internet al usarse).
Las rutas son relativas a la raíz del almacenamiento (``datasets/12/snapshots/34.parquet``).
"""

from __future__ import annotations

import contextlib
import posixpath
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import pyarrow.dataset as pads
import pyarrow.fs as pafs

from cuadro_mando.config import StorageBackend, StorageSettings


@dataclass
class Storage:
    filesystem: pafs.FileSystem
    root: str
    """Directorio (local) o ``bucket/prefijo`` (S3), sin barra final."""
    atomic_rename: bool
    """Si un ``move`` es atómico (local). En S3 una escritura ya lo es al cerrarse."""

    def full(self, path: str) -> str:
        return posixpath.join(self.root, path)

    def open_output(self, path: str) -> Any:
        full = self.full(path)
        self.filesystem.create_dir(posixpath.dirname(full), recursive=True)
        return self.filesystem.open_output_stream(full)

    def open_input(self, path: str) -> Any:
        return self.filesystem.open_input_stream(self.full(path))

    def temp_path(self, path: str) -> str:
        """Ruta temporal junto a ``path`` (para escribir y luego mover)."""
        if not self.atomic_rename:
            return path
        return f"{path}.{uuid.uuid4().hex}.tmp"

    def commit(self, temp: str, path: str) -> None:
        if temp != path:
            self.filesystem.move(self.full(temp), self.full(path))

    def size(self, path: str) -> int:
        info = self.filesystem.get_file_info(self.full(path))
        return int(info.size or 0)

    def exists(self, path: str) -> bool:
        return bool(self.filesystem.get_file_info(self.full(path)).type != pafs.FileType.NotFound)

    def delete(self, path: str) -> None:
        with contextlib.suppress(FileNotFoundError, OSError):
            self.filesystem.delete_file(self.full(path))

    def dataset(self, path: str) -> pads.Dataset:
        return pads.dataset(self.full(path), format="parquet", filesystem=self.filesystem)


def _proxy(url: str) -> dict[str, Any]:
    parsed = urlparse(url)
    options: dict[str, Any] = {
        "scheme": parsed.scheme or "http",
        "host": parsed.hostname or "",
        "port": parsed.port or (443 if parsed.scheme == "https" else 3128),
    }
    if parsed.username:
        options["username"] = parsed.username
        options["password"] = parsed.password or ""
    return options


def storage_from_settings(settings: StorageSettings) -> Storage:
    if settings.backend is StorageBackend.LOCAL:
        root = settings.path.resolve()
        root.mkdir(parents=True, exist_ok=True)
        return Storage(pafs.LocalFileSystem(), root.as_posix(), atomic_rename=True)
    kwargs: dict[str, Any] = {
        "region": settings.s3_region,
        "scheme": settings.s3_scheme,
        "endpoint_override": settings.s3_endpoint,
        "force_virtual_addressing": not settings.s3_force_path_style,
        "check_directory_existence_before_creation": False,
    }
    if settings.s3_access_key and settings.s3_secret_key:
        kwargs["access_key"] = settings.s3_access_key.get_secret_value()
        kwargs["secret_key"] = settings.s3_secret_key.get_secret_value()
    if settings.s3_ca_file:
        kwargs["tls_ca_file_path"] = str(settings.s3_ca_file)
    if settings.s3_proxy:
        kwargs["proxy_options"] = _proxy(settings.s3_proxy)
    filesystem = pafs.S3FileSystem(**{k: v for k, v in kwargs.items() if v is not None})
    s3_root = posixpath.join(settings.s3_bucket or "", settings.s3_prefix.strip("/"))
    return Storage(filesystem, s3_root.rstrip("/"), atomic_rename=False)
