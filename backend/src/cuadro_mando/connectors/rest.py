"""Fuentes REST: peticiones con autenticación y paginación, y su respuesta como tabla.

Una consulta REST es una petición (``RestRequest``) a una fuente (``RestSource``: URL base,
autenticación, cabeceras, proxy y CA). La respuesta, en JSON, CSV o Excel, se convierte en filas:

- JSON: la lista de registros está en ``records_path`` (``data.items``) o es la respuesta entera.
  Sin ``columns``, cada clave es una columna; los objetos anidados se aplanan (``cliente_nombre``)
  y las listas quedan como texto JSON. Con ``columns``, cada columna sale de una ruta del registro
  y puede declarar su tipo.
- CSV y Excel: la primera fila son los nombres de las columnas.

Los tipos se deducen de los valores (entero, número, sí/no; el resto, texto) salvo los
declarados. Las páginas se piden mientras haya más y no se pase del límite de filas; el resultado
se monta en memoria (está acotado por ese límite) y se entrega como ``QueryStream``, igual que el
de una consulta SQL.

Los valores de los parámetros se sustituyen en ``{nombre}`` dentro de la ruta, los parámetros de
la URL, las cabeceras y los textos del cuerpo. Solo se siguen URL de la misma fuente: un enlace a
la página siguiente que apunte a otro servidor es un error (no se le envían las credenciales).
"""

from __future__ import annotations

import csv
import datetime as dt
import decimal
import io
import json
import re
import ssl
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal
from urllib.parse import quote, urljoin, urlsplit

import httpx2
import pyarrow as pa
from pydantic import BaseModel, ConfigDict, Field, field_validator

from cuadro_mando.connectors.query import QueryLimits, QueryStream
from cuadro_mando.connectors.types import TIMESTAMP_TZ, Column
from cuadro_mando.db.models import ServerEngine

PLACEHOLDER = re.compile(r"\{\{|\}\}|\{([A-Za-z_]\w*)\}")
MAX_ERROR_BODY = 300


class RestError(Exception):
    """Fallo de la fuente o de la respuesta, con un mensaje para el usuario."""


class RestAuth(StrEnum):
    NONE = "none"
    BASIC = "basic"
    """Usuario y contraseña."""
    BEARER = "bearer"
    """Token fijo en ``Authorization: Bearer``."""
    API_KEY = "api_key"
    """Clave en una cabecera o en un parámetro de la URL."""
    OAUTH2 = "oauth2"
    """OAuth2 *client credentials*: usuario = client_id, secreto = client_secret."""


@dataclass(frozen=True, slots=True)
class RestSource:
    base_url: str
    auth: RestAuth = RestAuth.NONE
    username: str | None = None
    secret: str | None = None
    api_key_name: str = "X-API-Key"
    api_key_in: Literal["header", "query"] = "header"
    token_url: str | None = None
    scope: str | None = None
    headers: Mapping[str, str] = field(default_factory=dict)
    proxy: str | None = None
    tls_verify: bool = True
    ca_cert: str | None = None
    timeout_seconds: int = 30

    def __repr__(self) -> str:  # sin el secreto
        return f"RestSource({self.base_url}, auth={self.auth}, proxy={self.proxy is not None})"


ColumnType = Literal["string", "integer", "number", "boolean", "date", "datetime"]


class RestColumn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    path: str = Field(min_length=1, max_length=500, description="Ruta en el registro: `a.b.c`.")
    type: ColumnType | None = Field(default=None, description="Vacío: se deduce de los valores.")


class Pagination(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["none", "page", "offset", "cursor", "next_url", "link_header"] = "none"
    page_param: str = "page"
    first_page: int = 1
    size_param: str | None = Field(default=None, description="Parámetro con el tamaño de página.")
    offset_param: str = "offset"
    limit_param: str = "limit"
    page_size: int | None = Field(default=None, ge=1, le=10_000)
    cursor_param: str = "cursor"
    cursor_path: str | None = Field(default=None, description="Ruta del cursor siguiente.")
    next_url_path: str | None = Field(default=None, description="Ruta de la URL siguiente.")
    max_pages: int = Field(default=100, ge=1, le=10_000)


class RestRequest(BaseModel):
    """Definición de una consulta REST (se guarda como JSON en el texto de la consulta)."""

    model_config = ConfigDict(extra="forbid")  # una clave mal escrita es un error, no se ignora

    method: Literal["GET", "POST"] = "GET"
    path: str = Field(default="", max_length=2000, description="Relativa a la URL de la fuente.")
    query: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    body: Any = None
    format: Literal["json", "csv", "xlsx"] = "json"
    records_path: str | None = None
    columns: list[RestColumn] | None = None
    csv_delimiter: str = Field(default=",", min_length=1, max_length=1)
    sheet: str | None = None
    pagination: Pagination = Field(default_factory=Pagination)

    @field_validator("path")
    @classmethod
    def _relative(cls, value: str) -> str:
        if urlsplit(value).scheme or value.startswith("//"):
            raise ValueError("La ruta es relativa a la URL de la fuente")
        return value

    def placeholders(self) -> set[str]:
        """Parámetros que usa la petición (``{nombre}``)."""
        texts = [self.path, *self.query.values(), *self.headers.values(), *_strings(self.body)]
        return {m.group(1) for t in texts for m in PLACEHOLDER.finditer(t) if m.group(1)}


def parse_request(text: str) -> RestRequest:
    """La petición guardada en el texto de una consulta REST."""
    try:
        return RestRequest.model_validate_json(text)
    except ValueError as exc:
        raise RestError(f"La definición de la petición no es válida: {exc}") from exc


# --- Parámetros ---------------------------------------------------------------------------------


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ",".join(_text(v) for v in value)
    return str(value)


def render(template: str, values: Mapping[str, Any], *, encode: bool = False) -> str:
    """Sustituye ``{nombre}`` por su valor (``{{`` y ``}}`` son llaves literales)."""

    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token in {"{{", "}}"}:
            return token[0]
        name = match.group(1)
        if name not in values:
            raise RestError(f"El parámetro «{name}» no está definido")
        text = _text(values[name])
        return quote(text, safe="") if encode else text

    return PLACEHOLDER.sub(replace, template)


def _render_body(value: Any, values: Mapping[str, Any]) -> Any:
    if isinstance(value, str):
        # Un texto que es solo un parámetro conserva el tipo del valor (número, lista…).
        whole = PLACEHOLDER.fullmatch(value)
        if whole and whole.group(1):
            if whole.group(1) not in values:
                raise RestError(f"El parámetro «{whole.group(1)}» no está definido")
            raw = values[whole.group(1)]
            return raw.isoformat() if isinstance(raw, (dt.date, dt.datetime)) else raw
        return render(value, values)
    if isinstance(value, dict):
        return {k: _render_body(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [_render_body(v, values) for v in value]
    return value


# --- HTTP ---------------------------------------------------------------------------------------


def _ssl(source: RestSource) -> ssl.SSLContext | bool:
    if not source.tls_verify:
        return False
    if source.ca_cert:
        context = ssl.create_default_context()
        context.load_verify_locations(cadata=source.ca_cert)
        return context
    return True


def _same_origin(url: str, base: str) -> bool:
    a, b = urlsplit(url), urlsplit(base)
    return (a.scheme, a.hostname, a.port) == (b.scheme, b.hostname, b.port)


def _error(response: httpx2.Response) -> RestError:
    body = response.text.strip().replace("\n", " ")[:MAX_ERROR_BODY]
    reason = response.reason_phrase or ""
    hint = {
        401: " Revisa las credenciales de la fuente.",
        403: " La fuente no permite el acceso con estas credenciales.",
        404: " Revisa la ruta de la petición.",
        429: " La fuente limita el número de peticiones: prueba más tarde.",
    }.get(response.status_code, "")
    return RestError(
        f"La fuente respondió {response.status_code} {reason}.{hint}"
        + (f" ({body})" if body else "")
    )


class Session:
    """Cliente HTTP de una fuente, con su autenticación (y el token OAuth2, si lo usa)."""

    def __init__(self, source: RestSource, *, transport: httpx2.BaseTransport | None = None):
        self.source = source
        self._token: str | None = None
        self.client = httpx2.Client(
            verify=_ssl(source),
            proxy=source.proxy,
            trust_env=source.proxy is None,
            timeout=httpx2.Timeout(source.timeout_seconds, connect=min(15, source.timeout_seconds)),
            transport=transport,
            follow_redirects=False,
        )

    def __enter__(self) -> Session:
        return self

    def __exit__(self, *_: object) -> None:
        self.client.close()

    def token(self, *, refresh: bool = False) -> str:
        """Token OAuth2 (*client credentials*), pedido una vez por sesión."""
        if self._token and not refresh:
            return self._token
        s = self.source
        if not s.token_url:
            raise RestError("Falta la URL del token OAuth2")
        data = {"grant_type": "client_credentials"} | ({"scope": s.scope} if s.scope else {})
        try:
            response = self.client.post(
                s.token_url, data=data, auth=(s.username or "", s.secret or "")
            )
        except httpx2.HTTPError as exc:
            raise RestError(f"No se pudo pedir el token OAuth2: {exc}") from exc
        if response.status_code >= 400:  # noqa: PLR2004
            raise RestError(f"Al pedir el token OAuth2: {_error(response)}")
        try:
            token = response.json()["access_token"]
        except (ValueError, KeyError, TypeError) as exc:
            raise RestError("La respuesta del token OAuth2 no trae «access_token»") from exc
        self._token = str(token)
        return self._token

    def _auth(self, headers: dict[str, str], params: dict[str, str], *, refresh: bool) -> Any:
        s = self.source
        if s.auth == RestAuth.BASIC:
            return (s.username or "", s.secret or "")
        if s.auth == RestAuth.BEARER:
            headers["Authorization"] = f"Bearer {s.secret or ''}"
        elif s.auth == RestAuth.API_KEY:
            if s.api_key_in == "query":
                params[s.api_key_name] = s.secret or ""
            else:
                headers[s.api_key_name] = s.secret or ""
        elif s.auth == RestAuth.OAUTH2:
            headers["Authorization"] = f"Bearer {self.token(refresh=refresh)}"
        return None

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        body: Any = None,
        send: Callable[[], dict[str, Any]] | None = None,
        check: bool = True,
    ) -> httpx2.Response:
        """Petición con la autenticación de la fuente.

        ``send`` da, en cada intento, lo que se envía (``content`` o ``files`` de httpx), para
        subir un fichero; sin él, ``body`` va como JSON en los POST. Con ``check``, una
        respuesta >= 400 es un ``RestError``.
        """
        if not _same_origin(url, self.source.base_url):
            raise RestError(f"No se siguen URL de otro servidor: {url}")
        for attempt in (1, 2):
            all_headers = {**self.source.headers, **(headers or {})}
            all_params = dict(params or {})
            auth = self._auth(all_headers, all_params, refresh=attempt == 2)  # noqa: PLR2004
            try:
                payload = send() if send else {"json": body if method == "POST" else None}
                response = self.client.request(
                    method,
                    url,
                    params=all_params or None,
                    headers=all_headers,
                    auth=auth,
                    **payload,
                )
            except httpx2.TimeoutException as exc:
                raise RestError(
                    f"La fuente no respondió en {self.source.timeout_seconds} s"
                ) from exc
            except httpx2.HTTPError as exc:
                raise RestError(f"No se pudo conectar con la fuente: {exc}") from exc
            # Un token OAuth2 caducado se renueva una vez.
            if response.status_code == 401 and self.source.auth == RestAuth.OAUTH2 and attempt == 1:  # noqa: PLR2004
                continue
            break
        if check and response.status_code >= 400:  # noqa: PLR2004
            raise _error(response)
        return response


# --- Respuesta a filas --------------------------------------------------------------------------


def get_path(data: Any, path: str | None) -> Any:
    """Valor en una ruta con puntos (``data.items``, ``resultados.0.id``); ``None`` si no está."""
    if not path:
        return data
    current = data
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None
    return current


def _flatten(record: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in record.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict) and value:
            out.update(_flatten(value, f"{name}_"))
        else:
            out[name] = value
    return out


def _json_records(data: Any, records_path: str | None) -> list[Any]:
    records = get_path(data, records_path)
    if records is None:
        if records_path:
            raise RestError(f"La respuesta no tiene «{records_path}»")
        return []
    if isinstance(records, dict):
        return [records]
    if not isinstance(records, list):
        raise RestError("La respuesta no es una lista de registros: indica dónde está la lista")
    return records


def _text_cell(value: str) -> Any:
    return None if value == "" else value


def _csv_records(content: bytes, delimiter: str) -> list[dict[str, Any]]:
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    return [{k: _text_cell(v or "") for k, v in row.items() if k is not None} for row in reader]


def _xlsx_records(content: bytes, sheet: str | None) -> list[dict[str, Any]]:
    import openpyxl  # noqa: PLC0415 (solo para Excel)

    try:
        book = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise RestError(f"La respuesta no es un Excel válido: {exc}") from exc
    try:
        if sheet is not None and sheet not in book.sheetnames:
            raise RestError(f"El Excel no tiene la hoja «{sheet}»")
        rows = (
            book[sheet].iter_rows(values_only=True)
            if sheet
            else book.active.iter_rows(values_only=True)
        )
        header = next(rows, None)
        if header is None:
            return []
        names = [str(h) if h is not None else f"columna_{i + 1}" for i, h in enumerate(header)]
        return [
            dict(zip(names, row, strict=False)) for row in rows if any(v is not None for v in row)
        ]
    finally:
        book.close()


# --- Tipos --------------------------------------------------------------------------------------

_INT = re.compile(r"^[+-]?\d{1,18}$")
_FLOAT = re.compile(r"^[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?$")


def _infer(values: Sequence[Any], *, from_text: bool) -> pa.DataType:  # noqa: PLR0911
    kinds = {type(v) for v in values if v is not None}
    if not kinds:
        return pa.string()
    if kinds == {bool}:
        return pa.bool_()
    if kinds <= {int}:
        return pa.int64()
    if kinds <= {int, float, decimal.Decimal}:
        return pa.float64()
    if kinds <= {dt.datetime}:
        return TIMESTAMP_TZ
    if kinds <= {dt.date}:
        return pa.date32()
    if from_text and kinds == {str}:
        texts = [v for v in values if v is not None]
        if all(_INT.match(t) for t in texts):
            return pa.int64()
        if all(_FLOAT.match(t) for t in texts):
            return pa.float64()
    return pa.string()


_DECLARED: dict[str, pa.DataType] = {
    "string": pa.string(),
    "integer": pa.int64(),
    "number": pa.float64(),
    "boolean": pa.bool_(),
    "date": pa.date32(),
    "datetime": TIMESTAMP_TZ,
}


def _to_string(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


_TRUE = {"true", "1", "sí", "si", "yes", "s", "y"}
_FALSE = {"false", "0", "no", "n"}


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE or text in _FALSE:
        return text in _TRUE
    raise ValueError(value)


def _to_int(value: Any) -> int:
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        raise ValueError(value)
    return int(value)


def _to_float(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError(value)  # noqa: TRY004 (se informa como valor que no encaja)
    return float(value)


def _to_date(value: Any) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value)[:10])


def _to_timestamp(value: Any) -> dt.datetime:
    moment = (
        value
        if isinstance(value, dt.datetime)
        else dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    )
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.UTC)
    return moment.astimezone(dt.UTC).replace(tzinfo=None)


def _converter(arrow_type: pa.DataType) -> Callable[[Any], Any]:
    for test, convert in (
        (pa.types.is_string, _to_string),
        (pa.types.is_boolean, _to_bool),
        (pa.types.is_integer, _to_int),
        (pa.types.is_floating, _to_float),
        (pa.types.is_date, _to_date),
        (pa.types.is_timestamp, _to_timestamp),
    ):
        if test(arrow_type):
            return convert
    return lambda v: v


def to_rows(
    records: Sequence[Any], columns: Sequence[RestColumn] | None, *, from_text: bool
) -> tuple[list[Column], list[tuple[Any, ...]]]:
    """Columnas (con tipo) y filas de una lista de registros."""
    if columns:
        names = [c.name for c in columns]
        raw = [
            [get_path(r, c.path) if isinstance(r, (dict, list)) else None for c in columns]
            for r in records
        ]
        declared = [c.type for c in columns]
    else:
        flat = [_flatten(r) if isinstance(r, dict) else {"valor": r} for r in records]
        names = list(dict.fromkeys(k for r in flat for k in r))
        raw = [[r.get(n) for n in names] for r in flat]
        declared = [None] * len(names)
    if len(set(names)) != len(names):
        raise RestError("Hay nombres de columna repetidos")
    by_column = list(zip(*raw, strict=True)) if raw else [()] * len(names)
    types = [
        _DECLARED[d] if d else _infer(values, from_text=from_text)
        for d, values in zip(declared, by_column, strict=True)
    ]
    converters = [_converter(t) for t in types]
    rows: list[tuple[Any, ...]] = []
    for i, record in enumerate(raw, start=1):
        row = []
        for name, value, arrow_type, convert in zip(names, record, types, converters, strict=True):
            try:
                row.append(None if value is None else convert(value))
            except (ValueError, TypeError, decimal.InvalidOperation) as exc:
                raise RestError(
                    f"Registro {i}: el valor {value!r} de «{name}» no es {arrow_type}"
                ) from exc
        rows.append(tuple(row))
    source_type = "texto" if from_text else "json"
    return [Column(n, source_type, t) for n, t in zip(names, types, strict=True)], rows


# --- Paginación ---------------------------------------------------------------------------------


@dataclass
class _ListCursor:
    rows: list[tuple[Any, ...]]
    _position: int = 0

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        chunk = self.rows[self._position : self._position + size]
        self._position += len(chunk)
        return chunk

    def close(self) -> None:
        self.rows = []


def _next_link(response: httpx2.Response) -> str | None:
    link = response.links.get("next")
    return link.get("url") if link else None


def _records(response: httpx2.Response, request: RestRequest) -> tuple[list[Any], Any]:
    if request.format == "csv":
        return _csv_records(response.content, request.csv_delimiter), None
    if request.format == "xlsx":
        return _xlsx_records(response.content, request.sheet), None
    try:
        data = response.json()
    except ValueError as exc:
        raise RestError("La respuesta no es JSON: revisa el formato de la petición") from exc
    return _json_records(data, request.records_path), data


@dataclass
class _Pager:
    """Estado de la paginación: qué parámetros lleva la siguiente petición y si hay más."""

    p: Pagination
    url: str
    page: int = 0
    offset: int = 0
    cursor: str | None = None
    followed: bool = False
    """La URL actual viene de la respuesta (``next_url``, ``Link``) y ya trae sus parámetros."""

    def params(self, query: Mapping[str, str]) -> dict[str, str] | None:
        p = self.p
        if self.followed:
            return None
        params = dict(query)
        if p.type == "page":
            params[p.page_param] = str(p.first_page + self.page)
            if p.size_param and p.page_size:
                params[p.size_param] = str(p.page_size)
        elif p.type == "offset":
            params[p.offset_param] = str(self.offset)
            if p.page_size:
                params[p.limit_param] = str(p.page_size)
        elif p.type == "cursor" and self.cursor is not None:
            params[p.cursor_param] = self.cursor
        return params

    def advance(self, batch: list[Any], data: Any, response: httpx2.Response) -> bool:
        """Prepara la siguiente petición; ``False`` si no hay más páginas."""
        p = self.p
        if p.type == "none" or not batch:
            return False
        if p.type in {"page", "offset"}:
            self.page += 1
            self.offset += len(batch)
            return not (p.page_size and len(batch) < p.page_size)
        if p.type == "cursor":
            value = get_path(data, p.cursor_path)
            self.cursor = None if value in (None, "", False) else str(value)
            return self.cursor is not None
        target = get_path(data, p.next_url_path) if p.type == "next_url" else _next_link(response)
        if not target:
            return False
        self.url = urljoin(str(response.url), str(target))
        self.followed = True
        return True


def fetch_records(
    session: Session,
    request: RestRequest,
    values: Mapping[str, Any],
    *,
    max_rows: int | None,
) -> tuple[list[Any], bool]:
    """Pide las páginas hasta que no haya más o se pase de ``max_rows``.

    Devuelve los registros (como mucho ``max_rows + 1``, para saber si se corta) y si se ha
    parado por el número máximo de páginas.
    """
    base = session.source.base_url.rstrip("/") + "/"
    pager = _Pager(
        request.pagination, urljoin(base, render(request.path.lstrip("/"), values, encode=True))
    )
    query = {k: render(v, values) for k, v in request.query.items()}
    headers = {k: render(v, values) for k, v in request.headers.items()}
    body = _render_body(request.body, values) if request.body is not None else None
    records: list[Any] = []
    for _ in range(request.pagination.max_pages):
        response = session.request(
            request.method, pager.url, params=pager.params(query), headers=headers, body=body
        )
        batch, data = _records(response, request)
        records.extend(batch)
        if max_rows is not None and len(records) > max_rows:
            return records[: max_rows + 1], False
        if not pager.advance(batch, data, response):
            return records, False
    return records, True


def execute(
    source: RestSource,
    request: RestRequest,
    values: Mapping[str, Any],
    limits: QueryLimits | None = None,
    *,
    transport: httpx2.BaseTransport | None = None,
) -> QueryStream:
    """Ejecuta la petición y devuelve el resultado como el de una consulta SQL."""
    limits = limits or QueryLimits()
    with Session(source, transport=transport) as session:
        records, page_limit = fetch_records(session, request, values, max_rows=limits.max_rows)
    columns, rows = to_rows(records, request.columns, from_text=request.format != "json")
    stream = QueryStream(
        engine=ServerEngine.REST,
        cursor=_ListCursor(rows),
        limits=limits,
        columns=columns,
        _types=[c.arrow_type for c in columns],
    )
    if page_limit:
        stream.truncated = True
    return stream


def check(
    source: RestSource, path: str = "", *, transport: httpx2.BaseTransport | None = None
) -> int:
    """Prueba la fuente: pide ``path`` (con su autenticación) y devuelve el código HTTP."""
    with Session(source, transport=transport) as session:
        url = urljoin(source.base_url.rstrip("/") + "/", path.lstrip("/"))
        return session.request("GET", url).status_code
