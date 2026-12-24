"""Configuración común de pytest.

- Las pruebas en ``tests/integration`` se marcan automáticamente como ``integration``.
- Los servicios externos se levantan bajo demanda (solo si alguna prueba usa el fixture) y una
  vez por sesión.
- ``--internal-db`` (o ``TEST_INTERNAL_DB``) elige el motor de la BBDD interna: ``postgres`` u
  ``oracle``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support import containers
from tests.support.containers import DbParams, LdapParams

INTERNAL_DB_ENGINES = ("postgres", "oracle")
_PODMAN_SOCKET = Path(f"/run/user/{os.getuid()}/podman/podman.sock")


def _usable(socket: Path) -> bool:
    return socket.exists() and os.access(socket, os.R_OK | os.W_OK)


def _configure_container_runtime() -> None:
    """Usa el socket de Podman del usuario si el de Docker no existe o no es accesible
    (p. ej. Docker activo pero el usuario no pertenece al grupo ``docker``)."""
    if "DOCKER_HOST" in os.environ or _usable(Path("/var/run/docker.sock")):
        return
    if _usable(_PODMAN_SOCKET):
        os.environ["DOCKER_HOST"] = f"unix://{_PODMAN_SOCKET}"
        os.environ.setdefault("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", str(_PODMAN_SOCKET))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--internal-db",
        choices=INTERNAL_DB_ENGINES,
        default=os.environ.get("TEST_INTERNAL_DB", "postgres"),
        help="Motor de la BBDD interna para las pruebas de integración (postgres u oracle).",
    )


def pytest_configure(config: pytest.Config) -> None:
    _configure_container_runtime()


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        path = item.path.as_posix()
        if "/tests/integration/" in path:
            item.add_marker(pytest.mark.integration)
        elif "/tests/unit/" in path:
            item.add_marker(pytest.mark.unit)


@pytest.fixture(scope="session")
def postgres_db() -> Iterator[DbParams]:
    with containers.postgres() as params:
        yield params


@pytest.fixture(scope="session")
def mariadb_db() -> Iterator[DbParams]:
    with containers.mariadb() as params:
        yield params


@pytest.fixture(scope="session")
def oracle_db() -> Iterator[DbParams]:
    with containers.oracle() as params:
        yield params


@pytest.fixture(scope="session")
def internal_db(request: pytest.FixtureRequest) -> DbParams:
    """BBDD interna de la aplicación según ``--internal-db``."""
    engine: str = request.config.getoption("--internal-db")
    params: DbParams = request.getfixturevalue(f"{engine}_db")
    return params


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    with containers.redis() as url:
        yield url


@pytest.fixture(scope="session")
def ldap_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[LdapParams]:
    with containers.ldap(tmp_path_factory.mktemp("ldap")) as params:
        yield params


@pytest.fixture(scope="session")
def postgres_tls(tmp_path_factory: pytest.TempPathFactory) -> Iterator[containers.TlsDbParams]:
    with containers.postgres_tls(tmp_path_factory.mktemp("pg-tls")) as params:
        yield params


@pytest.fixture(scope="session")
def s3_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[containers.S3Params]:
    with containers.s3(tmp_path_factory.mktemp("s3")) as params:
        yield params


@pytest.fixture(scope="session")
def smb_server() -> Iterator[containers.SmbParams]:
    with containers.smb() as params:
        yield params


@pytest.fixture(scope="session")
def sftp_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[containers.SftpParams]:
    with containers.sftp(tmp_path_factory.mktemp("sftp")) as params:
        yield params
