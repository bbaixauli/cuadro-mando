"""Autenticación contra LDAP / Active Directory con ``ldap3``.

Se usa ``ldap3`` por ser Python puro (sin libldap en la imagen). Flujo:

1. Modo ``search``: bind con la cuenta de servicio, búsqueda del usuario y bind con su DN.
   Modo ``direct``: bind con ``user_dn_template``. Si la plantilla es un DN se lee esa entrada (las
   ACL habituales solo dejan al usuario leer la suya); si no (``{username}@dominio`` en AD), se
   busca con ``user_search_filter``.
2. Lectura de grupos (con anidados) por el atributo de miembro, con la cuenta de servicio si está
   configurada (también en modo ``direct``) o con la conexión del propio usuario.

Contraseñas vacías se rechazan siempre: en LDAP un bind con contraseña vacía es un bind anónimo
que el servidor puede aceptar.
"""

from __future__ import annotations

import re
import ssl
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http import HTTPStatus

import structlog
from ldap3 import BASE, NONE, SUBTREE, Connection, Server, Tls
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars

from cuadro_mando.api.errors import AppError
from cuadro_mando.config import LdapBindMode, LdapSettings

log = structlog.get_logger(__name__)

# Mismo juego de caracteres que los nombres de usuario locales: evita inyecciones en el DN del
# modo direct (los filtros, además, se escapan).
_USERNAME_RE = re.compile(r"^[A-Za-z0-9._@-]{1,100}$")
AD_MATCHING_RULE_IN_CHAIN = "1.2.840.113556.1.4.1941"
MAX_NESTING = 10


class LdapUnavailableError(AppError):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "ldap_unavailable"

    def __init__(self) -> None:
        super().__init__(
            "No se puede conectar con el directorio (LDAP). Inténtalo más tarde o contacta con un "
            "administrador."
        )


@dataclass(frozen=True)
class LdapGroup:
    dn: str
    name: str

    def matches(self, value: str) -> bool:
        """``value`` es el DN o el nombre del grupo (sin distinguir mayúsculas)."""
        value = value.strip().lower()
        return value in {self.dn.lower(), self.name.lower()}


@dataclass(frozen=True)
class LdapUser:
    dn: str
    username: str
    display_name: str
    email: str | None
    groups: frozenset[LdapGroup] = frozenset()
    attributes: dict[str, list[str]] = field(default_factory=dict)

    def in_group(self, value: str) -> bool:
        return any(g.matches(value) for g in self.groups)


def _required(value: str | None, name: str) -> str:
    """Valor obligatorio según el modo (la configuración ya lo valida al arrancar)."""
    if not value:
        msg = f"Falta CM_LDAP__{name.upper()}"
        raise RuntimeError(msg)
    return value


def _values(entry_attrs: dict[str, list[object]], name: str) -> list[str]:
    for key, values in entry_attrs.items():
        if key.lower() == name.lower():
            return [v.decode() if isinstance(v, bytes) else str(v) for v in values]
    return []


def _first(entry_attrs: dict[str, list[object]], name: str) -> str | None:
    values = _values(entry_attrs, name)
    return values[0] if values else None


def ldap_server(url: str, settings: LdapSettings) -> Server:
    """Servidor de ``ldap3`` para una URL, con el TLS de la configuración."""
    tls = Tls(
        validate=ssl.CERT_REQUIRED if settings.tls_verify else ssl.CERT_NONE,
        ca_certs_file=str(settings.ca_file) if settings.ca_file else None,
        ca_certs_data=settings.ca_pem,
        version=ssl.PROTOCOL_TLS_CLIENT,
    )
    return Server(
        url,
        use_ssl=url.lower().startswith("ldaps://"),
        tls=tls,
        get_info=NONE,
        connect_timeout=settings.timeout_seconds,
    )


class LdapAuthenticator:
    def __init__(self, settings: LdapSettings) -> None:
        self.settings = settings
        self._servers = [ldap_server(url, settings) for url in settings.urls]

    # --- Conexiones ---

    def _open(self, dn: str, password: str) -> tuple[Connection, bool]:
        """Conecta con el primer servidor disponible (en orden) y hace el bind.

        No se usa ``ServerPool`` de ldap3 porque espera 10 s tras recorrer los servidores sin éxito.
        """
        errors: list[str] = []
        for server in self._servers:
            conn = Connection(
                server,
                user=dn,
                password=password,
                read_only=True,
                receive_timeout=self.settings.timeout_seconds,
                raise_exceptions=False,
            )
            try:
                conn.open()
                if self.settings.start_tls and not server.ssl:
                    conn.start_tls()
                return conn, conn.bind()
            except LDAPException as exc:
                if conn.socket is not None:  # ldap3 no lo cierra si falla la conexión
                    conn.socket.close()
                conn.unbind()
                errors.append(f"{server.host}:{server.port}: {type(exc).__name__}: {exc}")
                log.warning("ldap_servidor_no_disponible", servidor=server.host, error=str(exc))
        log.error("ldap_no_disponible", errores=errors)
        raise LdapUnavailableError

    @contextmanager
    def _bind(self, dn: str, password: str) -> Iterator[Connection | None]:
        """Conexión con bind como ``dn``; ``None`` si las credenciales no son válidas.

        Errores de red o TLS en todos los servidores ⇒ ``LdapUnavailableError``.
        """
        conn, ok = self._open(dn, password)
        try:
            if not ok:
                if conn.result.get("result") == 49:  # noqa: PLR2004 (invalidCredentials)
                    log.info("ldap_credenciales_invalidas", dn=dn)
                else:
                    log.warning("ldap_bind_fallido", dn=dn, resultado=conn.result)
                yield None
            else:
                yield conn
        finally:
            conn.unbind()

    @contextmanager
    def _service(self) -> Iterator[Connection]:
        s = self.settings
        dn = _required(s.bind_dn, "bind_dn")
        password = _required(
            s.bind_password.get_secret_value() if s.bind_password else None, "bind_password"
        )
        with self._bind(dn, password) as conn:
            if conn is None:
                log.error("ldap_cuenta_de_servicio_rechazada", dn=s.bind_dn)
                raise LdapUnavailableError
            yield conn

    # --- Búsquedas (también las usa el diagnóstico) ---

    def _attributes(self) -> list[str]:
        s = self.settings
        return sorted({s.display_name_attribute, s.email_attribute, *s.extra_attributes})

    def find_user(
        self, conn: Connection, username: str, *, dn: str | None = None
    ) -> tuple[str, dict[str, list[object]]] | None:
        """Entrada del usuario: búsqueda por filtro o, con ``dn``, lectura de esa entrada."""
        s = self.settings
        if dn is not None:
            conn.search(dn, "(objectClass=*)", search_scope=BASE, attributes=self._attributes())
        else:
            conn.search(
                s.user_search_base,
                s.user_search_filter.format(username=escape_filter_chars(username)),
                search_scope=SUBTREE,
                attributes=self._attributes(),
                size_limit=2,
            )
        entries = [e for e in conn.response or [] if e.get("type") == "searchResEntry"]
        if len(entries) != 1:
            if len(entries) > 1:
                log.warning("ldap_usuario_ambiguo", username=username)
            return None
        return entries[0]["dn"], dict(entries[0]["attributes"])

    def groups(self, conn: Connection, user_dn: str) -> frozenset[LdapGroup]:
        s = self.settings
        if not s.group_search_base:
            return frozenset()
        member = s.group_member_attribute
        if s.ad_matching_rule_in_chain:
            filters = [f"({member}:{AD_MATCHING_RULE_IN_CHAIN}:={escape_filter_chars(user_dn)})"]
            return frozenset(self._search_groups(conn, filters))

        found: dict[str, LdapGroup] = {}
        frontier = [user_dn]
        for _ in range(MAX_NESTING if s.nested_groups else 1):
            members = "".join(f"({member}={escape_filter_chars(dn)})" for dn in frontier)
            new = [
                g for g in self._search_groups(conn, [f"(|{members})"]) if g.dn.lower() not in found
            ]
            if not new:
                break
            found.update({g.dn.lower(): g for g in new})
            frontier = [g.dn for g in new]
        return frozenset(found.values())

    def _search_groups(self, conn: Connection, filters: Iterable[str]) -> list[LdapGroup]:
        s = self.settings
        conn.search(
            _required(s.group_search_base, "group_search_base"),
            f"(&{s.group_filter}{''.join(filters)})",
            search_scope=SUBTREE,
            attributes=[s.group_name_attribute],
        )
        groups = []
        for entry in conn.response or []:
            if entry.get("type") != "searchResEntry":
                continue
            name = _first(dict(entry["attributes"]), s.group_name_attribute) or entry["dn"]
            groups.append(LdapGroup(dn=entry["dn"], name=name))
        return groups

    def make_user(
        self, username: str, dn: str, attrs: dict[str, list[object]], groups: frozenset[LdapGroup]
    ) -> LdapUser:
        s = self.settings
        return LdapUser(
            dn=dn,
            username=username,
            display_name=_first(attrs, s.display_name_attribute) or username,
            email=_first(attrs, s.email_attribute),
            groups=groups,
            attributes={name: _values(attrs, name) for name in s.extra_attributes},
        )

    # --- API ---

    def authenticate(self, username: str, password: str) -> LdapUser | None:
        """Usuario del directorio si las credenciales son válidas; ``None`` si no."""
        username = username.strip().lower()
        if not password or not _USERNAME_RE.fullmatch(username):
            return None
        if self.settings.bind_mode == LdapBindMode.DIRECT:
            return self._authenticate_direct(username, password)
        return self._authenticate_search(username, password)

    def lookup(self, username: str) -> LdapUser | None:
        """Usuario del directorio leído con la cuenta de servicio (sin su contraseña).

        ``None`` si no aparece. Sin cuenta de servicio, ``RuntimeError``; sin servidor,
        :class:`LdapUnavailableError`.
        """
        username = username.strip().lower()
        with self._service() as service:
            found = self.find_user(service, username)
            if found is None:
                return None
            dn, attrs = found
            return self.make_user(username, dn, attrs, self.groups(service, dn))

    def _authenticate_search(self, username: str, password: str) -> LdapUser | None:
        with self._service() as service:
            found = self.find_user(service, username)
            if found is None:
                s = self.settings
                log.warning(
                    "ldap_usuario_no_encontrado",
                    username=username,
                    base=s.user_search_base,
                    filtro=s.user_search_filter.format(username=escape_filter_chars(username)),
                )
                return None
            dn, attrs = found
            with self._bind(dn, password) as conn:
                if conn is None:
                    return None
            return self.make_user(username, dn, attrs, self.groups(service, dn))

    def _authenticate_direct(self, username: str, password: str) -> LdapUser | None:
        template = _required(self.settings.user_dn_template, "user_dn_template")
        bind_dn = template.format(username=username)
        is_dn = "=" in template
        with self._bind(bind_dn, password) as conn:
            if conn is None:
                return None
            found = self.find_user(conn, username, dn=bind_dn if is_dn else None)
            if found is None:
                log.warning("ldap_usuario_no_encontrado_tras_bind", username=username)
                return None
            dn, attrs = found
            if self.settings.bind_dn and self.settings.bind_password:
                with self._service() as service:
                    groups = self.groups(service, dn)
            else:
                groups = self.groups(conn, dn)
            return self.make_user(username, dn, attrs, groups)
