"""Contenedores de prueba (testcontainers) y parámetros de conexión.

Cada servicio puede sustituirse por uno ya existente mediante variables de entorno, lo que permite
usar servicios del CI o una BBDD real (p. ej. Oracle 19c) sin levantar contenedores:

- ``TEST_POSTGRES_URL``, ``TEST_MARIADB_URL``, ``TEST_ORACLE_URL``: URL estilo SQLAlchemy
  (``postgresql+psycopg://u:p@host:5432/db``, ``mysql+pymysql://...``,
  ``oracle+oracledb://u:p@host:1521/?service_name=FREEPDB1``).
- ``TEST_REDIS_URL``: ``redis://host:6379/0``.
- ``TEST_S3_URL``: ``http://clave:secreto@host:puerto/bucket`` (S3 compatible).
- ``TEST_LDAP_URL`` (+ ``TEST_LDAP_BIND_DN``, ``TEST_LDAP_BIND_PASSWORD``, ``TEST_LDAP_BASE_DN``,
  ``TEST_LDAP_CA_FILE``).
- ``TEST_SMB_URL``: ``smb://usuario:contraseña@host:445/recurso`` (carpeta de red).
- ``TEST_SFTP_URL`` (+ ``TEST_SFTP_KEY_FILE``, clave privada autorizada para ese usuario):
  ``sftp://usuario:contraseña@host:22/carpeta``.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from testcontainers.community.mysql import MySqlContainer
from testcontainers.community.oracle import OracleDbContainer
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

from tests.support.tls import create_server_cert

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

IMAGES = {
    "postgres": os.environ.get("TEST_POSTGRES_IMAGE", "docker.io/library/postgres:17-alpine"),
    "mariadb": os.environ.get("TEST_MARIADB_IMAGE", "docker.io/library/mariadb:11.8"),
    "oracle": os.environ.get("TEST_ORACLE_IMAGE", "docker.io/gvenzl/oracle-free:23-slim-faststart"),
    "redis": os.environ.get("TEST_REDIS_IMAGE", "docker.io/library/redis:8-alpine"),
    "ldap": os.environ.get("TEST_LDAP_IMAGE", "docker.io/osixia/openldap:1.5.0"),
    # Servidor S3 compatible (MinIO ya no publica imágenes).
    "s3": os.environ.get("TEST_S3_IMAGE", "docker.io/chrislusf/seaweedfs:4.59"),
    "smb": os.environ.get("TEST_SMB_IMAGE", "docker.io/dockurr/samba:4.21"),
    "sftp": os.environ.get("TEST_SFTP_IMAGE", "docker.io/atmoz/sftp:alpine"),
}


@dataclass(frozen=True)
class DbParams:
    """Parámetros de conexión a una BBDD de prueba."""

    engine: str  # postgres | mariadb | oracle
    host: str
    port: int
    user: str
    password: str
    database: str  # nombre de BBDD o service_name en Oracle

    @property
    def sqlalchemy_url(self) -> str:
        auth = f"{quote(self.user, safe='')}:{quote(self.password, safe='')}"
        match self.engine:
            case "postgres":
                return f"postgresql+psycopg://{auth}@{self.host}:{self.port}/{self.database}"
            case "mariadb":
                return f"mysql+pymysql://{auth}@{self.host}:{self.port}/{self.database}"
            case "oracle":
                return (
                    f"oracle+oracledb://{auth}@{self.host}:{self.port}/"
                    f"?service_name={self.database}"
                )
        raise ValueError(self.engine)

    @classmethod
    def from_url(cls, engine: str, url: str) -> DbParams:
        parts = urlsplit(url)
        database = parts.path.lstrip("/")
        if engine == "oracle":
            database = parse_qs(parts.query).get("service_name", [database or "FREEPDB1"])[0]
        default_port = {"postgres": 5432, "mariadb": 3306, "oracle": 1521}[engine]
        return cls(
            engine=engine,
            host=parts.hostname or "localhost",
            port=parts.port or default_port,
            user=unquote(parts.username or ""),
            password=unquote(parts.password or ""),
            database=database,
        )


LDAP_TLS_HOSTNAME = "ldap.example.org"


@dataclass(frozen=True)
class LdapParams:
    """Parámetros de un servidor LDAP de prueba."""

    host: str
    port: int
    tls_port: int | None
    base_dn: str
    bind_dn: str
    bind_password: str
    ca_file: Path | None


def _container_host(container: DockerContainer) -> str:
    return container.get_container_host_ip()


@contextmanager
def postgres() -> Iterator[DbParams]:
    if url := os.environ.get("TEST_POSTGRES_URL"):
        yield DbParams.from_url("postgres", url)
        return
    with PostgresContainer(
        IMAGES["postgres"], username="test", password="test", dbname="test", driver=None
    ) as c:
        yield DbParams(
            "postgres", _container_host(c), int(c.get_exposed_port(5432)), "test", "test", "test"
        )


@contextmanager
def mariadb() -> Iterator[DbParams]:
    if url := os.environ.get("TEST_MARIADB_URL"):
        yield DbParams.from_url("mariadb", url)
        return
    with MySqlContainer(
        IMAGES["mariadb"],
        username="test",
        password="test",
        dbname="test",
        root_password="test",
        # El servidor temporal de inicialización también imprime «ready» pero con «port: 0».
        wait_strategy_check_string=r"ready for connections.*port: 3306",
    ) as c:
        yield DbParams(
            "mariadb", _container_host(c), int(c.get_exposed_port(3306)), "test", "test", "test"
        )


@contextmanager
def oracle() -> Iterator[DbParams]:
    if url := os.environ.get("TEST_ORACLE_URL"):
        yield DbParams.from_url("oracle", url)
        return
    with OracleDbContainer(
        IMAGES["oracle"], oracle_password="test", username="test", password="test"
    ) as c:
        yield DbParams(
            "oracle", _container_host(c), int(c.get_exposed_port(1521)), "test", "test", "FREEPDB1"
        )


@contextmanager
def redis() -> Iterator[str]:
    if url := os.environ.get("TEST_REDIS_URL"):
        yield url
        return
    with RedisContainer(IMAGES["redis"]) as c:
        yield f"redis://{_container_host(c)}:{c.get_exposed_port(6379)}/0"


@dataclass(frozen=True)
class S3Params:
    endpoint: str
    """host:puerto"""
    bucket: str
    access_key: str
    secret_key: str
    scheme: str = "http"


S3_CONFIG = """{"identities": [{"name": "pruebas",
  "credentials": [{"accessKey": "cmpruebas", "secretKey": "cmpruebas-secreto"}],
  "actions": ["Admin", "Read", "Write", "List", "Tagging"]}]}"""


@contextmanager
def s3(tmp_dir: Path) -> Iterator[S3Params]:
    """Servidor S3 compatible (SeaweedFS) con un usuario de pruebas; el bucket se crea aparte."""
    if url := os.environ.get("TEST_S3_URL"):
        parts = urlsplit(url)
        yield S3Params(
            endpoint=f"{parts.hostname}:{parts.port or 443}",
            bucket=parts.path.strip("/") or "cuadro-mando-pruebas",
            access_key=unquote(parts.username or ""),
            secret_key=unquote(parts.password or ""),
            scheme=parts.scheme,
        )
        return
    config = tmp_dir / "s3.json"
    config.write_text(S3_CONFIG, encoding="utf-8")
    config.chmod(0o644)
    container = (
        DockerContainer(
            IMAGES["s3"],
            _wait_strategy=LogMessageWaitStrategy(re.compile(r"S3 API Server|s3 server", re.I)),
        )
        .with_volume_mapping(str(config), "/etc/seaweedfs/s3.json", "ro")
        .with_command("server -dir=/data -s3 -s3.port=8333 -s3.config=/etc/seaweedfs/s3.json")
        .with_exposed_ports(8333)
    )
    with container as c:
        params = S3Params(
            endpoint=f"{_container_host(c)}:{c.get_exposed_port(8333)}",
            bucket="cuadro-mando-pruebas",
            access_key="cmpruebas",
            secret_key="cmpruebas-secreto",
        )
        _wait_for_s3(params)
        yield params


def _wait_for_s3(params: S3Params, timeout: float = 60) -> None:
    """El log aparece antes de que el servidor acepte peticiones: se espera a poder listar."""
    import pyarrow.fs as pafs  # noqa: PLC0415

    fs = pafs.S3FileSystem(
        access_key=params.access_key,
        secret_key=params.secret_key,
        endpoint_override=params.endpoint,
        scheme=params.scheme,
        region="us-east-1",
        allow_bucket_creation=True,
    )
    deadline = time.monotonic() + timeout
    while True:
        try:
            fs.create_dir(params.bucket)
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)
        else:
            return


@contextmanager
def ldap(tmp_dir: Path) -> Iterator[LdapParams]:
    """OpenLDAP con datos de prueba (``fixtures/ldap/*.ldif``) y TLS con CA autofirmada propia."""
    if url := os.environ.get("TEST_LDAP_URL"):
        parts = urlsplit(url)
        ca = os.environ.get("TEST_LDAP_CA_FILE")
        secure = parts.scheme == "ldaps"
        port = parts.port or (636 if secure else 389)
        yield LdapParams(
            host=parts.hostname or "localhost",
            port=port,
            tls_port=port if secure else None,
            base_dn=os.environ["TEST_LDAP_BASE_DN"],
            bind_dn=os.environ["TEST_LDAP_BIND_DN"],
            bind_password=os.environ["TEST_LDAP_BIND_PASSWORD"],
            ca_file=Path(ca) if ca else None,
        )
        return

    certs = create_server_cert(tmp_dir / "certs", [LDAP_TLS_HOSTNAME, "localhost"])
    # Sin dhparam.pem, la imagen genera unos parámetros DH de 2048 bits al arrancar: a veces
    # tarda más que la espera. Se usa el grupo estándar ffdhe2048 (RFC 7919), que es público.
    shutil.copyfile(FIXTURES / "tls" / "ffdhe2048.dh", certs.ca_file.parent / "dhparam.pem")
    container = (
        DockerContainer(
            IMAGES["ldap"],
            _wait_strategy=LogMessageWaitStrategy(re.compile(r"slapd starting")),
            hostname=LDAP_TLS_HOSTNAME,
        )
        .with_env("LDAP_ORGANISATION", "Pruebas")
        .with_env("LDAP_DOMAIN", "example.org")
        .with_env("LDAP_ADMIN_PASSWORD", "admin")
        .with_env("LDAP_TLS_VERIFY_CLIENT", "never")
        .with_env("LDAP_TLS_CRT_FILENAME", certs.cert_file.name)
        .with_env("LDAP_TLS_KEY_FILENAME", certs.key_file.name)
        .with_env("LDAP_TLS_CA_CRT_FILENAME", certs.ca_file.name)
        .with_volume_mapping(
            str(FIXTURES / "ldap"),
            "/container/service/slapd/assets/config/bootstrap/ldif/custom",
            "ro",
        )
        .with_volume_mapping(
            str(certs.ca_file.parent), "/container/service/slapd/assets/certs", "ro"
        )
        # Copia los servicios a /container/run para poder montar las carpetas en solo lectura.
        .with_command("--copy-service")
        .with_exposed_ports(389, 636)
    )
    with container as c:
        yield LdapParams(
            host=_container_host(c),
            port=int(c.get_exposed_port(389)),
            tls_port=int(c.get_exposed_port(636)),
            base_dn="dc=example,dc=org",
            bind_dn="cn=admin,dc=example,dc=org",
            bind_password="admin",
            ca_file=certs.ca_file,
        )


@dataclass(frozen=True)
class TlsDbParams:
    db: DbParams
    ca_file: Path
    hostname: str
    """Nombre del certificado del servidor (el host al que se conecta)."""


@contextmanager
def postgres_tls(tmp_dir: Path) -> Iterator[TlsDbParams]:
    """PostgreSQL con TLS y certificado firmado por una CA de pruebas propia."""
    certs = create_server_cert(tmp_dir / "certs", ["localhost", "postgres-tls"])
    # PostgreSQL exige que la clave sea del usuario postgres y no legible por otros: se copian.
    script = (
        "cp /certs/server.crt /certs/server.key /tmp/ && chown postgres /tmp/server.* && "
        "chmod 600 /tmp/server.key && exec docker-entrypoint.sh postgres -c ssl=on "
        "-c ssl_cert_file=/tmp/server.crt -c ssl_key_file=/tmp/server.key"
    )
    container = (
        DockerContainer(
            IMAGES["postgres"],
            _wait_strategy=LogMessageWaitStrategy(
                re.compile(r"database system is ready to accept connections"), times=2
            ),
        )
        .with_env("POSTGRES_USER", "test")
        .with_env("POSTGRES_PASSWORD", "test")
        .with_env("POSTGRES_DB", "test")
        .with_volume_mapping(str(certs.ca_file.parent), "/certs", "ro")
        .with_kwargs(entrypoint=["sh", "-c", script])
        .with_exposed_ports(5432)
    )
    with container as c:
        db = DbParams(
            "postgres", "localhost", int(c.get_exposed_port(5432)), "test", "test", "test"
        )
        _wait_for_postgres(db)
        yield TlsDbParams(db=db, ca_file=certs.ca_file, hostname="localhost")


def _wait_for_postgres(db: DbParams, timeout: float = 60) -> None:
    """Espera a poder conectar: el mensaje del log llega antes de que el puerto esté listo."""
    import psycopg  # noqa: PLC0415

    deadline = time.monotonic() + timeout
    while True:
        try:
            psycopg.connect(
                host=db.host,
                port=db.port,
                user=db.user,
                password=db.password,
                dbname=db.database,
                connect_timeout=5,
            ).close()
        except psycopg.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)
        else:
            return


@dataclass(frozen=True)
class SmbParams:
    """Carpeta de red (Samba) de prueba."""

    host: str
    port: int
    share: str
    username: str
    password: str

    @property
    def address(self) -> str:
        return f"\\\\{self.host}\\{self.share}"


@contextmanager
def smb() -> Iterator[SmbParams]:
    """Samba con un recurso de lectura y escritura para un usuario."""
    if url := os.environ.get("TEST_SMB_URL"):
        parts = urlsplit(url)
        yield SmbParams(
            host=parts.hostname or "localhost",
            port=parts.port or 445,
            share=parts.path.strip("/"),
            username=unquote(parts.username or ""),
            password=unquote(parts.password or ""),
        )
        return
    container = (
        DockerContainer(
            IMAGES["smb"], _wait_strategy=LogMessageWaitStrategy(re.compile(r"smbd version"))
        )
        .with_env("NAME", "envios")
        .with_env("USER", "envios")
        .with_env("PASS", "secreto")
        .with_exposed_ports(445)
    )
    with container as c:
        params = SmbParams(
            host=_container_host(c),
            port=int(c.get_exposed_port(445)),
            share="envios",
            username="envios",
            password="secreto",
        )
        _wait_for_tcp(params.host, params.port)
        yield params


def _wait_for_tcp(host: str, port: int, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            with socket.create_connection((host, port), timeout=2):
                return
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)


@dataclass(frozen=True)
class SftpParams:
    """Servidor SFTP de prueba: usuario con contraseña y con clave, y una carpeta escribible."""

    host: str
    port: int
    username: str
    password: str
    private_key: str
    """Clave privada (OpenSSH, sin frase de paso) autorizada para el usuario."""
    folder: str

    def address(self, folder: str | None = None) -> str:
        return f"sftp://{self.host}:{self.port}/{self.folder if folder is None else folder}"


def _ssh_key() -> tuple[str, str]:
    """Clave Ed25519 nueva: (privada en OpenSSH, pública para authorized_keys)."""
    key = ed25519.Ed25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
        .decode()
    )
    return private, public


@contextmanager
def sftp(tmp_dir: Path) -> Iterator[SftpParams]:
    """OpenSSH (atmoz/sftp) con el usuario ``envios`` enjaulado y la carpeta ``subidas``."""
    if url := os.environ.get("TEST_SFTP_URL"):
        parts = urlsplit(url)
        yield SftpParams(
            host=parts.hostname or "localhost",
            port=parts.port or 22,
            username=unquote(parts.username or ""),
            password=unquote(parts.password or ""),
            private_key=Path(os.environ["TEST_SFTP_KEY_FILE"]).read_text(),
            folder=parts.path.strip("/"),
        )
        return
    private, public = _ssh_key()
    keys = tmp_dir / "keys"
    keys.mkdir(parents=True)
    (keys / "pruebas.pub").write_text(public + "\n")
    keys.chmod(0o755)
    (keys / "pruebas.pub").chmod(0o644)
    container = (
        DockerContainer(
            IMAGES["sftp"],
            _wait_strategy=LogMessageWaitStrategy(re.compile(r"Server listening on")),
        )
        .with_command("envios:secreto:1001::subidas")
        .with_volume_mapping(str(keys), "/home/envios/.ssh/keys", "ro")
        .with_exposed_ports(22)
    )
    with container as c:
        params = SftpParams(
            host=_container_host(c),
            port=int(c.get_exposed_port(22)),
            username="envios",
            password="secreto",
            private_key=private,
            folder="subidas",
        )
        _wait_for_tcp(params.host, params.port)
        yield params
