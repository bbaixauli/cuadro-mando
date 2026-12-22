"""Pruebas de humo: los servicios de prueba arrancan y aceptan conexiones."""

import ssl

import ldap3
import oracledb
import psycopg
import pymysql
import pytest
import redis as redis_lib

from tests.support.containers import LDAP_TLS_HOSTNAME, DbParams, LdapParams


def test_postgres(postgres_db: DbParams) -> None:
    with psycopg.connect(
        host=postgres_db.host,
        port=postgres_db.port,
        user=postgres_db.user,
        password=postgres_db.password,
        dbname=postgres_db.database,
    ) as conn:
        assert conn.execute("select 1").fetchone() == (1,)


def test_mariadb(mariadb_db: DbParams) -> None:
    conn = pymysql.connect(
        host=mariadb_db.host,
        port=mariadb_db.port,
        user=mariadb_db.user,
        password=mariadb_db.password,
        database=mariadb_db.database,
    )
    with conn, conn.cursor() as cur:
        cur.execute("select 1")
        assert cur.fetchone() == (1,)


@pytest.mark.slow
def test_oracle(oracle_db: DbParams) -> None:
    with (
        oracledb.connect(
            user=oracle_db.user,
            password=oracle_db.password,
            host=oracle_db.host,
            port=oracle_db.port,
            service_name=oracle_db.database,
        ) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("select 1 from dual")
        assert cur.fetchone() == (1,)


def test_internal_db_seleccionada(internal_db: DbParams) -> None:
    assert internal_db.engine in {"postgres", "oracle"}


def test_redis(redis_url: str) -> None:
    with redis_lib.Redis.from_url(redis_url) as client:
        assert client.ping()


def test_ldap_bind_y_busqueda(ldap_server: LdapParams) -> None:
    server = ldap3.Server(ldap_server.host, port=ldap_server.port)
    conn = ldap3.Connection(server, ldap_server.bind_dn, ldap_server.bind_password)
    # Sin auto_bind ni ``with``: ldap3 no hace unbind al salir si la conexión ya estaba enlazada.
    assert conn.bind()
    try:
        conn.search(f"ou=grupos,{ldap_server.base_dn}", "(cn=analistas)", attributes=["member"])
        assert len(conn.entries[0].member) == 2
    finally:
        conn.unbind()


def test_ldaps_con_ca_propia(ldap_server: LdapParams) -> None:
    assert ldap_server.tls_port is not None
    assert ldap_server.ca_file is not None
    tls = ldap3.Tls(
        ca_certs_file=str(ldap_server.ca_file),
        validate=ssl.CERT_REQUIRED,
        # Se conecta por el puerto publicado; el certificado es para el hostname del contenedor.
        valid_names=[LDAP_TLS_HOSTNAME],
    )
    server = ldap3.Server(ldap_server.host, port=ldap_server.tls_port, use_ssl=True, tls=tls)
    conn = ldap3.Connection(server, "uid=ana,ou=usuarios,dc=example,dc=org", "ana-pass")
    assert conn.bind()
    try:
        assert conn.extend.standard.who_am_i() == "dn:uid=ana,ou=usuarios,dc=example,dc=org"
    finally:
        conn.unbind()
