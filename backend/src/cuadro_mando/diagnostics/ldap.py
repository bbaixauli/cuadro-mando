"""Diagnóstico por pasos de LDAP / Active Directory.

1. Configuración: lo que se puede revisar sin conectar (contraseñas sin cifrar, CA, grupos…).
2. Por cada servidor de ``CM_LDAP__URLS``: DNS, TCP, TLS (ldaps:// o StartTLS) y respuesta LDAP
   (rootDSE). Si alguno responde, los que fallan quedan como aviso: el login usa el siguiente,
   pero espera a que el primero falle.
3. Cuenta de servicio, bases de búsqueda, filtros de usuarios (y sus atributos) y de grupos, y
   que existan los grupos configurados (los de los roles y el requerido).
4. Con un usuario: búsqueda (y, si no aparece, con qué atributo sí aparecería), contraseña,
   grupos y grupo requerido.

No registra contraseñas: el resultado solo lleva DN, nombre, correo, atributos y grupos.
"""

from __future__ import annotations

import socket
import ssl
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from ldap3 import BASE, SUBTREE, Connection
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars

from cuadro_mando.auth.ldap import (
    _USERNAME_RE,
    LdapAuthenticator,
    LdapUser,
    ldap_server,
)
from cuadro_mando.config import LdapBindMode, LdapSettings, tls_context
from cuadro_mando.connectors.errors import describe
from cuadro_mando.diagnostics import Diagnosis, Done, Step, StepFailed, StepStatus
from cuadro_mando.diagnostics.catalog import Kind, explain
from cuadro_mando.diagnostics.network import connect_tcp, resolve, tcp, tls

# ExtendedRequest StartTLS (RFC 4511 §4.14), messageID 1: se envía a mano para poder revisar el
# certificado con el mismo paso TLS que ldaps://.
_START_TLS_OID = b"1.3.6.1.4.1.1466.20037"
_START_TLS_REQUEST = (
    b"\x30\x1d\x02\x01\x01\x77\x18\x80" + bytes([len(_START_TLS_OID)]) + _START_TLS_OID
)
_EXTENDED_RESPONSE = 0x78
_ROOT_DSE_ATTRIBUTES = [
    "namingContexts",
    "defaultNamingContext",
    "vendorName",
    "vendorVersion",
    "dnsHostName",
]
# Atributos con los que se prueba a encontrar al usuario si el filtro configurado no lo encuentra.
_USER_ATTRIBUTES = ["uid", "sAMAccountName", "userPrincipalName", "cn", "mail"]
_LDAP_NO_SUCH_OBJECT = 32
_LDAP_SIZE_LIMIT_EXCEEDED = 4


@dataclass(frozen=True, slots=True)
class _Url:
    url: str
    host: str
    port: int
    secure: bool


def _parse(url: str) -> _Url:
    parts = urlsplit(url)
    secure = parts.scheme.lower() == "ldaps"
    if parts.scheme.lower() not in {"ldap", "ldaps"} or not parts.hostname:
        raise StepFailed(
            f"URL de LDAP no válida: «{url}».",
            "Usa ldap://host:389 o ldaps://host:636.",
            code="LDAP-config",
        )
    return _Url(url, parts.hostname, parts.port or (636 if secure else 389), secure)


def _ssl_context(s: LdapSettings) -> ssl.SSLContext:
    return tls_context(s.ca_file, s.ca_pem, verify=s.tls_verify)


# --- Configuración -------------------------------------------------------------------------


def check_config(s: LdapSettings) -> Done:
    if not s.urls:
        raise StepFailed(
            "No hay servidores LDAP configurados.",
            "Define CM_LDAP__URLS, p. ej. ldaps://dc1.empresa.local (separa varios con comas).",
            code="LDAP-config",
        )
    for url in s.urls:
        _parse(url)
    if s.ca_file and not s.ca_file.is_file():
        raise StepFailed(
            f"No existe el fichero de CA «{s.ca_file}».",
            "CM_LDAP__CA_FILE es una ruta dentro del contenedor: monta el fichero como volumen "
            "(p. ej. ./certs:/certs:ro) y usa esa ruta.",
            code="LDAP-config",
        )
    warnings = []
    if not s.enabled:
        warnings.append("LDAP está desactivado (CM_LDAP__ENABLED=false): el login no lo usa.")
    plain = [u for u in s.urls if not u.lower().startswith("ldaps://")]
    if plain and not s.start_tls:
        warnings.append(
            f"Las contraseñas viajan sin cifrar a {', '.join(plain)}: usa ldaps:// o "
            "CM_LDAP__START_TLS=true."
        )
    if not s.tls_verify:
        warnings.append(
            "No se verifica el certificado del directorio (CM_LDAP__TLS_VERIFY=false): úsalo "
            "solo para pruebas."
        )
    if not s.group_search_base:
        warnings.append(
            "Sin CM_LDAP__GROUP_SEARCH_BASE no se leen grupos: no se asignan roles por grupo ni "
            "se puede exigir un grupo."
        )
    mode = (
        "búsqueda con cuenta de servicio"
        if s.bind_mode == LdapBindMode.SEARCH
        else "bind directo con plantilla de DN"
    )
    servers = len(s.urls)
    return Done(
        f"Modo {s.bind_mode} ({mode}), {servers} servidor{'es' if servers > 1 else ''}.",
        warning=" ".join(warnings) or None,
    )


# --- Servidores ----------------------------------------------------------------------------


def _start_tls_socket(u: _Url, timeout: float) -> socket.socket:
    """Socket tras pedir StartTLS: listo para negociar TLS."""
    sock = connect_tcp(u.host, u.port, timeout)
    try:
        sock.sendall(_START_TLS_REQUEST)
        answer = sock.recv(512)
    except OSError:
        sock.close()
        raise
    code = _start_tls_result(answer)
    if code != 0:
        sock.close()
        raise StepFailed(
            "El servidor no acepta StartTLS"
            + (f" (código LDAP {code})." if code is not None else ": no responde como LDAP."),
            "Usa ldaps:// (puerto 636) o revisa que el servidor tenga TLS configurado.",
            code="LDAP-starttls",
        )
    return sock


def _start_tls_result(answer: bytes) -> int | None:
    """``resultCode`` de la respuesta a StartTLS; ``None`` si no parece LDAP."""
    if not answer.startswith(b"\x30"):
        return None
    at = answer.find(bytes([_EXTENDED_RESPONSE]))
    enum = answer.find(b"\x0a\x01", at)
    if at < 0 or enum < 0 or enum + 2 >= len(answer):
        return None
    return answer[enum + 2]


def _root_dse(u: _Url, s: LdapSettings) -> Done:
    """Conexión anónima y lectura del rootDSE: confirma que es un servidor LDAP."""
    conn = Connection(
        ldap_server(u.url, s),
        read_only=True,
        receive_timeout=s.timeout_seconds,
        raise_exceptions=False,
    )
    try:
        conn.open()
        if s.start_tls and not u.secure:
            conn.start_tls()
        conn.search("", "(objectClass=*)", search_scope=BASE, attributes=_ROOT_DSE_ATTRIBUTES)
        response, result = list(conn.response or []), dict(conn.result or {})
    except LDAPException as exc:
        raise StepFailed(
            f"El puerto responde, pero no como un servidor LDAP: {describe(exc)}",
            "Revisa el puerto (389 ldap://, 636 ldaps://; en AD 3268/3269 para el catálogo "
            "global) y el esquema de la URL.",
            code="PROTOCOLO",
        ) from exc
    finally:
        if conn.socket is not None and conn.closed:
            conn.socket.close()
        conn.unbind()
    entries = [e for e in response if e.get("type") == "searchResEntry"]
    if not entries:
        return Done(
            f"Responde como LDAP (no deja leer el rootDSE de forma anónima: "
            f"{result.get('description', '?')}).",
            value=[],
        )
    attrs = dict(entries[0]["attributes"])
    contexts = [str(c) for c in attrs.get("namingContexts", [])]
    vendor = " ".join(
        str(v) for key in ("vendorName", "vendorVersion") for v in _as_list(attrs.get(key))
    )
    host = " ".join(str(v) for v in _as_list(attrs.get("dnsHostName")))
    described = ", ".join(x for x in (vendor, host) if x)
    return Done(
        f"Servidor LDAP{f' ({described})' if described else ''}. Contextos: "
        f"{', '.join(contexts) or '—'}.",
        value=contexts,
        detail={"naming_contexts": contexts},
    )


def _as_list(value: object) -> list[object]:
    if value is None:
        return []
    return list(value) if isinstance(value, list | tuple) else [value]


def _server(u: _Url, s: LdapSettings) -> tuple[Diagnosis, list[str]]:
    d = Diagnosis(Kind.LDAP)
    timeout = float(s.timeout_seconds)
    d.run("dns", "Resolución DNS", lambda: resolve(u.host, u.port))
    d.run("tcp", "Conexión TCP", lambda: tcp(u.host, u.port, timeout))
    context = _ssl_context(s)
    if u.secure:
        d.run(
            "tls",
            "TLS (ldaps)",
            lambda: tls(
                lambda: connect_tcp(u.host, u.port, timeout), u.host, context, verify=s.tls_verify
            ),
        )
    elif s.start_tls:
        d.run(
            "tls",
            "StartTLS",
            lambda: tls(
                lambda: _start_tls_socket(u, timeout), u.host, context, verify=s.tls_verify
            ),
        )
    else:
        d.skip("tls", "TLS", "Sin cifrar: ldap:// sin StartTLS.")
    contexts = d.run("ldap", "Servidor LDAP", lambda: _root_dse(u, s))
    return d, contexts or []


def _servers(d: Diagnosis, s: LdapSettings) -> tuple[_Url, list[str]] | None:
    """Prueba los servidores en orden; devuelve el primero que responde."""
    results = [(u, *_server(u, s)) for u in map(_parse, s.urls)]
    working = next(((u, contexts) for u, sub, contexts in results if sub.ok), None)
    several = len(results) > 1
    for u, sub, _ in results:
        for step in sub.steps:
            if several:
                step.key = f"{u.host}:{u.port}.{step.key}"
                step.title = f"{step.title} · {u.host}:{u.port}"
            if step.status == StepStatus.FAILED and working is not None:
                step.status = StepStatus.WARNING
                step.hint = (
                    f"El login sigue funcionando con {working[0].url}, pero antes espera a que "
                    f"este servidor falle. {step.hint or ''}"
                ).strip()
            d.steps.append(step)
    return working


# --- Binds y búsquedas ---------------------------------------------------------------------


def _bind_failure(conn: Connection, who: str) -> StepFailed:
    result = conn.result or {}
    message = (
        f"{result.get('description', 'error')} ({result.get('result', '?')}): "
        f"{result.get('message', '')}".strip()
    )
    found = explain(message, Kind.LDAP)
    return StepFailed(
        f"El directorio rechaza el bind de {who}: {message}",
        found.hint if found else None,
        code=found.code if found else None,
    )


@contextmanager
def _bound(url: str, s: LdapSettings, dn: str, password: str, who: str) -> Iterator[Connection]:
    conn = Connection(
        ldap_server(url, s),
        user=dn,
        password=password,
        read_only=True,
        receive_timeout=s.timeout_seconds,
        raise_exceptions=False,
    )
    try:
        conn.open()
        if s.start_tls and not url.lower().startswith("ldaps://"):
            conn.start_tls()
        if not conn.bind():
            raise _bind_failure(conn, who)
        yield conn
    finally:
        if conn.socket is not None and conn.closed:
            conn.socket.close()
        conn.unbind()


def _under(base: str, contexts: list[str]) -> bool:
    base = base.replace(" ", "").lower()
    return any(base.endswith(c.replace(" ", "").lower()) for c in contexts)


def _base(conn: Connection, base: str, setting: str, contexts: list[str]) -> Done:
    if not base:
        return Done(
            "Sin base: se busca en todo el directorio.",
            warning=f"Define {setting}: en Active Directory la búsqueda desde la raíz suele "
            "fallar por las referencias a otros dominios.",
        )
    conn.search(base, "(objectClass=*)", search_scope=BASE, attributes=[])
    result = conn.result or {}
    if result.get("result") == _LDAP_NO_SUCH_OBJECT:
        raise StepFailed(
            f"No existe «{base}» en el directorio.",
            f"Revisa {setting}"
            + (f": el servidor tiene {', '.join(contexts)}." if contexts else "."),
            code="LDAP-32",
        )
    if result.get("result") != 0:
        raise StepFailed(
            f"No se puede leer «{base}»: {result.get('description')} ({result.get('result')}).",
            "La cuenta con la que se busca no tiene permiso de lectura en esa rama.",
            code=f"LDAP-{result.get('result')}",
        )
    warning = None
    if contexts and not _under(base, contexts):
        warning = f"No está bajo ninguno de los contextos del servidor ({', '.join(contexts)})."
    return Done(f"Existe «{base}».", warning=warning)


def _count(conn: Connection, base: str, search_filter: str) -> list[dict[str, object]]:
    conn.search(base, search_filter, search_scope=SUBTREE, attributes=[], size_limit=2)
    return [e for e in conn.response or [] if e.get("type") == "searchResEntry"]


def _search_user(conn: Connection, s: LdapSettings, username: str) -> Done:
    search_filter = s.user_search_filter.format(username=escape_filter_chars(username))
    entries = _count(conn, s.user_search_base, search_filter)
    if len(entries) > 1:
        raise StepFailed(
            f"Hay varias entradas con {search_filter} en «{s.user_search_base}».",
            "El login exige que el filtro encuentre una sola: restringe la base o el filtro.",
            code="LDAP-ambiguo",
        )
    if not entries:
        hint = (
            "Revisa el nombre de usuario, la base (CM_LDAP__USER_SEARCH_BASE) y el filtro "
            "(CM_LDAP__USER_SEARCH_FILTER)."
        )
        for attribute in _USER_ATTRIBUTES:
            if f"({attribute.lower()}=" in s.user_search_filter.lower():
                continue
            alternative = f"({attribute}={escape_filter_chars(username)})"
            if len(_count(conn, s.user_search_base, alternative)) == 1:
                hint = (
                    f"Con {alternative} sí aparece: cambia CM_LDAP__USER_SEARCH_FILTER a "
                    f"({attribute}={{username}})."
                )
                break
        raise StepFailed(
            f"No hay ninguna entrada con {search_filter} en «{s.user_search_base or '(raíz)'}».",
            hint,
            code="LDAP-usuario",
        )
    return Done(f"{entries[0]['dn']}", value=str(entries[0]["dn"]))


# --- Usuarios y grupos del directorio (sin usuario concreto) --------------------------------

_SAMPLE = 5


def _entries(
    conn: Connection, base: str, search_filter: str, attributes: list[str], setting: str
) -> list[dict[str, Any]]:
    try:
        conn.search(
            base,
            search_filter,
            search_scope=SUBTREE,
            attributes=attributes,
            size_limit=_SAMPLE,
        )
    except LDAPException as exc:
        raise StepFailed(
            f"El filtro {search_filter} no es válido: {describe(exc)}",
            f"Revisa {setting}: debe ir entre paréntesis, p. ej. (uid={{username}}).",
            code="LDAP-filtro",
        ) from exc
    result = (conn.result or {}).get("result")
    if result not in {0, _LDAP_SIZE_LIMIT_EXCEEDED}:
        description = (conn.result or {}).get("description")
        raise StepFailed(
            f"La búsqueda con {search_filter} falla: {description} ({result}).",
            f"Revisa {setting} y los permisos de lectura de la cuenta de servicio.",
            code=f"LDAP-{result}",
        )
    return [e for e in conn.response or [] if e.get("type") == "searchResEntry"]


def _has(entry: dict[str, Any], attribute: str) -> bool:
    attrs = {k.lower(): v for k, v in dict(entry.get("attributes") or {}).items()}
    value = attrs.get(attribute.lower())
    return bool(value) if isinstance(value, list) else value not in {None, ""}


def _directory_users(conn: Connection, s: LdapSettings) -> Done:
    """El filtro de usuarios (con ``*`` como usuario) encuentra entradas con sus atributos."""
    search_filter = s.user_search_filter.format(username="*")
    attributes = sorted({s.display_name_attribute, s.email_attribute, *s.extra_attributes})
    entries = _entries(
        conn, s.user_search_base, search_filter, attributes, "CM_LDAP__USER_SEARCH_FILTER"
    )
    if not entries:
        return Done(
            f"Ningún usuario con {search_filter} en «{s.user_search_base or '(raíz)'}».",
            warning="Nadie podría entrar: revisa CM_LDAP__USER_SEARCH_BASE y "
            "CM_LDAP__USER_SEARCH_FILTER.",
        )
    missing = [a for a in attributes if not any(_has(e, a) for e in entries)]
    sample = f"{len(entries)}{'+' if len(entries) >= _SAMPLE else ''}"
    message = f"Encuentra usuarios ({sample}), p. ej. {entries[0]['dn']}."
    warning = None
    if missing:
        warning = (
            f"Ninguno de los usuarios de muestra tiene {', '.join(missing)}: revisa los "
            "atributos de nombre, correo y adicionales (CM_LDAP__DISPLAY_NAME_ATTRIBUTE, "
            "CM_LDAP__EMAIL_ATTRIBUTE, CM_LDAP__EXTRA_ATTRIBUTES)."
        )
    return Done(message, warning=warning, detail={"sample": [str(e["dn"]) for e in entries]})


def _directory_groups(conn: Connection, s: LdapSettings) -> Done:
    entries = _entries(
        conn,
        s.group_search_base or "",
        s.group_filter,
        [s.group_name_attribute],
        "CM_LDAP__GROUP_FILTER",
    )
    if not entries:
        return Done(
            f"Ningún grupo con {s.group_filter} en «{s.group_search_base}».",
            warning="Nadie recibiría roles por grupo: revisa CM_LDAP__GROUP_SEARCH_BASE y "
            "CM_LDAP__GROUP_FILTER.",
        )
    sample = f"{len(entries)}{'+' if len(entries) >= _SAMPLE else ''}"
    unnamed = [e for e in entries if not _has(e, s.group_name_attribute)]
    return Done(
        f"Encuentra grupos ({sample}), p. ej. {entries[0]['dn']}.",
        warning=f"Hay grupos sin «{s.group_name_attribute}»: se identificarán por su DN. "
        "Revisa CM_LDAP__GROUP_NAME_ATTRIBUTE."
        if unnamed
        else None,
    )


def _wanted_groups(
    s: LdapSettings, role_groups: Mapping[str, Sequence[str]]
) -> dict[str, list[str]]:
    """Grupos que la configuración espera encontrar → para qué (roles o grupo requerido)."""
    wanted: dict[str, list[str]] = {}
    for group, roles in role_groups.items():
        wanted.setdefault(group, []).extend(f"rol «{r}»" for r in roles)
    if s.required_group:
        wanted.setdefault(s.required_group, []).append("grupo requerido")
    return wanted


def _group_exists(conn: Connection, s: LdapSettings, group: str) -> bool:
    if "=" in group:
        conn.search(group, s.group_filter, search_scope=BASE, attributes=[])
    else:
        conn.search(
            s.group_search_base or "",
            f"(&{s.group_filter}({s.group_name_attribute}={escape_filter_chars(group)}))",
            search_scope=SUBTREE,
            attributes=[],
            size_limit=1,
        )
    return any(e.get("type") == "searchResEntry" for e in conn.response or [])


def _known_groups(conn: Connection, s: LdapSettings, wanted: dict[str, list[str]]) -> Done:
    missing = {g: uses for g, uses in wanted.items() if not _group_exists(conn, s, g)}
    if s.required_group and s.required_group in missing:
        raise StepFailed(
            f"No existe el grupo requerido «{s.required_group}»: nadie podría entrar.",
            "Revisa CM_LDAP__REQUIRED_GROUP (DN o nombre) y CM_LDAP__GROUP_SEARCH_BASE.",
            code="LDAP-grupo",
        )
    found = len(wanted) - len(missing)
    if missing:
        listed = "; ".join(f"«{g}» ({', '.join(uses)})" for g, uses in sorted(missing.items()))
        return Done(
            f"Existen {found} de {len(wanted)}.",
            warning=f"No se encuentran: {listed}. Revisa los grupos LDAP de esos roles.",
            detail={"missing": sorted(missing)},
        )
    return Done(f"Existen los {len(wanted)} grupos configurados.")


# --- Diagnóstico ---------------------------------------------------------------------------


@dataclass(slots=True)
class LdapDiagnosis:
    diagnosis: Diagnosis
    user: LdapUser | None = None
    """Usuario leído del directorio (con sus grupos), si se ha indicado uno y se ha encontrado."""


def diagnose_ldap(
    s: LdapSettings,
    username: str | None = None,
    password: str | None = None,
    *,
    role_groups: Mapping[str, Sequence[str]] | None = None,
) -> LdapDiagnosis:
    """Diagnóstico completo; ``role_groups`` (grupo → roles) permite comprobar que existen."""
    d = Diagnosis(Kind.LDAP)
    out = LdapDiagnosis(d)
    try:
        _diagnose(d, out, s, username, password, role_groups or {})
    finally:
        _complete(d, s, with_user=username is not None)
    return out


def _complete(d: Diagnosis, s: LdapSettings, *, with_user: bool) -> None:
    """Añade como omitidos los pasos a los que no se ha llegado por un fallo anterior."""
    planned = [
        ("service", "Cuenta de servicio"),
        ("user_base", "Base de usuarios"),
        ("users", "Filtro de usuarios"),
    ]
    if s.group_search_base:
        planned += [("group_base", "Base de grupos"), ("group_filter", "Filtro de grupos")]
    if with_user:
        planned += [("user", "Usuario"), ("password", "Contraseña"), ("groups", "Grupos")]
        if s.required_group:
            planned.append(("required_group", "Grupo requerido"))
    present = {step.key for step in d.steps}
    for key, title in planned:
        if key not in present and d.stopped:
            d.steps.append(Step(key, title, StepStatus.SKIPPED))


def _diagnose(  # noqa: PLR0917 (pasos de un mismo flujo)
    d: Diagnosis,
    out: LdapDiagnosis,
    s: LdapSettings,
    username: str | None,
    password: str | None,
    role_groups: Mapping[str, Sequence[str]],
) -> None:
    d.run("config", "Configuración", lambda: check_config(s))
    if d.stopped:
        return
    working = _servers(d, s)
    if working is None:
        return
    url, contexts = working
    with ExitStack() as stack:

        def bind(dn: str, secret: str, who: str) -> Callable[[], Done]:
            def check() -> Done:
                conn = stack.enter_context(_bound(url.url, s, dn, secret, who))
                return Done(f"Bind correcto como «{dn}».", value=conn)

            return check

        service: Connection | None = None
        if s.bind_dn and s.bind_password:
            service = d.run(
                "service",
                "Cuenta de servicio",
                bind(s.bind_dn, s.bind_password.get_secret_value(), "la cuenta de servicio"),
            )
        else:
            d.skip("service", "Cuenta de servicio", "No hay cuenta de servicio (CM_LDAP__BIND_DN).")
        if service is not None:
            d.run(
                "user_base",
                "Base de usuarios",
                lambda: _base(service, s.user_search_base, "CM_LDAP__USER_SEARCH_BASE", contexts),
            )
            d.run("users", "Filtro de usuarios", lambda: _directory_users(service, s))
            if s.group_search_base:
                group_base = s.group_search_base
                d.run(
                    "group_base",
                    "Base de grupos",
                    lambda: _base(service, group_base, "CM_LDAP__GROUP_SEARCH_BASE", contexts),
                )
                d.run("group_filter", "Filtro de grupos", lambda: _directory_groups(service, s))
                wanted = _wanted_groups(s, role_groups)
                if wanted:
                    d.run(
                        "known_groups",
                        "Grupos configurados",
                        lambda: _known_groups(service, s, wanted),
                    )
        if username is not None:
            out.user = _diagnose_user(d, s, service, bind, username.strip().lower(), password)


def _fail(exc: StepFailed) -> Callable[[], Done]:
    def check() -> Done:
        raise exc

    return check


def _diagnose_user(  # noqa: PLR0917 (pasos de un mismo flujo)
    d: Diagnosis,
    s: LdapSettings,
    service: Connection | None,
    bind: Callable[[str, str, str], Callable[[], Done]],
    username: str,
    password: str | None,
) -> LdapUser | None:
    authenticator = LdapAuthenticator(s)
    if not _USERNAME_RE.fullmatch(username):
        d.run(
            "user",
            "Usuario",
            _fail(
                StepFailed(
                    f"«{username}» no es un nombre de usuario válido.",
                    "Solo letras, números y . _ @ -",
                    code="LDAP-usuario",
                )
            ),
        )
        return None
    search = s.bind_mode == LdapBindMode.SEARCH
    template = s.user_dn_template or "{username}"

    # 1. Localizar al usuario con la cuenta de servicio (en direct, solo si hay una).
    dn: str | None = None
    if service is not None and (search or s.user_search_base):
        dn = d.run("user", "Usuario", lambda: _search_user(service, s, username))
        if dn is None:
            return None
    elif search:
        return None  # sin cuenta de servicio el paso «service» ya ha fallado

    # 2. Contraseña: bind con el DN encontrado (search) o con la plantilla (direct).
    conn = service
    if password:
        bind_as = dn if search and dn else template.format(username=username)
        user_conn = d.run("password", "Contraseña", bind(bind_as, password, f"«{bind_as}»"))
        if user_conn is None:
            return None
        conn = conn or user_conn
        if dn is None:
            is_dn = "=" in template
            found = authenticator.find_user(user_conn, username, dn=bind_as if is_dn else None)
            dn = d.run(
                "user",
                "Usuario",
                (lambda: Done(found[0], value=found[0]))
                if found
                else _fail(
                    StepFailed(
                        "El bind es correcto, pero no se encuentra la entrada del usuario.",
                        "Revisa CM_LDAP__USER_SEARCH_BASE y CM_LDAP__USER_SEARCH_FILTER.",
                        code="LDAP-usuario",
                    )
                ),
            )
    else:
        d.skip("password", "Contraseña", "No se ha indicado: no se comprueba.")
    if conn is None or dn is None:
        d.skip(
            "groups",
            "Grupos",
            "En modo direct sin cuenta de servicio hace falta la contraseña para leer el usuario.",
        )
        return None

    return _user_groups(d, s, authenticator, conn, username, dn, as_user=conn is not service)


def _user_groups(  # noqa: PLR0917 (pasos de un mismo flujo)
    d: Diagnosis,
    s: LdapSettings,
    authenticator: LdapAuthenticator,
    conn: Connection,
    username: str,
    dn: str,
    *,
    as_user: bool,
) -> LdapUser:
    """Atributos, grupos y grupo requerido del usuario ya localizado."""
    found = authenticator.find_user(conn, username, dn=dn)
    attrs = found[1] if found else {}
    user = authenticator.make_user(username, dn, attrs, frozenset())
    if s.group_search_base:
        groups = d.run(
            "groups", "Grupos", lambda: _groups(authenticator, conn, dn, s, as_user=as_user)
        )
        if groups is not None:
            user = authenticator.make_user(username, dn, attrs, groups)
    else:
        d.skip("groups", "Grupos", "Sin CM_LDAP__GROUP_SEARCH_BASE no se leen grupos.")
    if s.required_group and not d.stopped:
        required = s.required_group
        d.run("required_group", "Grupo requerido", lambda: _required_group(user, required))
    return user


def _groups(
    authenticator: LdapAuthenticator,
    conn: Connection,
    dn: str,
    s: LdapSettings,
    *,
    as_user: bool,
) -> Done:
    groups = authenticator.groups(conn, dn)
    names = sorted(g.name for g in groups)
    if not names:
        warning = (
            f"No se encuentra ningún grupo en «{s.group_search_base}» con "
            f"{s.group_member_attribute}={dn}: no recibirá roles por grupo. Revisa "
            "CM_LDAP__GROUP_MEMBER_ATTRIBUTE (member, uniqueMember…) y CM_LDAP__GROUP_FILTER."
        )
        if as_user:
            warning += (
                " Los grupos se han buscado como el propio usuario, y muchos directorios no "
                "le dejan leerlos: configura una cuenta de servicio (CM_LDAP__BIND_DN)."
            )
        return Done("No pertenece a ningún grupo.", value=groups, warning=warning)
    return Done(
        f"{len(names)} grupo{'s' if len(names) > 1 else ''}: {', '.join(names)}.",
        value=groups,
        detail={"groups": [{"dn": g.dn, "name": g.name} for g in groups]},
    )


def _required_group(user: LdapUser, required: str) -> Done:
    if not user.in_group(required):
        raise StepFailed(
            f"No pertenece al grupo requerido «{required}»: no podrá entrar.",
            "Añádelo al grupo o revisa CM_LDAP__REQUIRED_GROUP (DN o nombre del grupo).",
            code="LDAP-grupo",
        )
    return Done(f"Pertenece a «{required}».")
