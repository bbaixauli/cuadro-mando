"""Fuentes REST contra un servidor simulado: autenticación, paginación y mapeo a tabla."""

from __future__ import annotations

import base64
import datetime as dt
import io
import json
from collections.abc import Callable
from typing import Any

import httpx2
import openpyxl
import pyarrow as pa
import pytest

from cuadro_mando.connectors.query import QueryLimits
from cuadro_mando.connectors.rest import (
    RestAuth,
    RestError,
    RestRequest,
    RestSource,
    check,
    execute,
    parse_request,
    render,
)

BASE = "https://api.ejemplo.test/v1"
Handler = Callable[[httpx2.Request], httpx2.Response]


def _run(
    handler: Handler,
    request: dict[str, Any],
    values: dict[str, Any] | None = None,
    *,
    source: RestSource | None = None,
    max_rows: int | None = None,
) -> pa.Table:
    stream = execute(
        source or RestSource(BASE),
        RestRequest.model_validate(request),
        values or {},
        QueryLimits(max_rows=max_rows),
        transport=httpx2.MockTransport(handler),
    )
    return stream.table().replace_schema_metadata({"truncated": str(stream.truncated)})


def _truncated(table: pa.Table) -> bool:
    return (table.schema.metadata or {}).get(b"truncated") == b"True"


def test_json_anidado_se_aplana_y_se_deducen_los_tipos() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == f"{BASE}/ventas?anio=2026"
        return httpx2.Response(
            200,
            json={
                "data": {
                    "items": [
                        {"id": 1, "importe": 10.5, "ok": True, "cliente": {"nombre": "Ana"}},
                        {"id": 2, "importe": 3, "ok": False, "etiquetas": ["a", "b"]},
                    ]
                }
            },
        )

    tabla = _run(
        handler,
        {"path": "/ventas", "query": {"anio": "{anio}"}, "records_path": "data.items"},
        {"anio": 2026},
    )
    assert tabla.schema.names == ["id", "importe", "ok", "cliente_nombre", "etiquetas"]
    assert tabla.schema.field("id").type == pa.int64()
    assert tabla.schema.field("importe").type == pa.float64()
    assert tabla.schema.field("ok").type == pa.bool_()
    assert tabla.column("cliente_nombre").to_pylist() == ["Ana", None]
    assert tabla.column("etiquetas").to_pylist() == [None, '["a", "b"]']


def test_columnas_declaradas_con_ruta_y_tipo() -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json=[
                {
                    "id": "7",
                    "fecha": "2026-03-01T10:00:00+01:00",
                    "dia": "2026-03-01",
                    "c": {"n": "X"},
                }
            ],
        )

    tabla = _run(
        handler,
        {
            "columns": [
                {"name": "id", "path": "id", "type": "integer"},
                {"name": "momento", "path": "fecha", "type": "datetime"},
                {"name": "dia", "path": "dia", "type": "date"},
                {"name": "cliente", "path": "c.n"},
            ]
        },
    )
    fila = tabla.to_pylist()[0]
    assert fila == {
        "id": 7,
        "momento": dt.datetime(2026, 3, 1, 9, 0, tzinfo=dt.UTC),
        "dia": dt.date(2026, 3, 1),
        "cliente": "X",
    }


def test_valor_que_no_encaja_en_el_tipo() -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=[{"n": "abc"}])

    with pytest.raises(RestError, match=r"Registro 1.*«n»"):
        _run(handler, {"columns": [{"name": "n", "path": "n", "type": "integer"}]})


@pytest.mark.parametrize(
    ("source", "comprobar"),
    [
        (
            RestSource(BASE, RestAuth.BASIC, username="u", secret="p"),
            lambda r: r.headers["authorization"] == "Basic " + base64.b64encode(b"u:p").decode(),
        ),
        (
            RestSource(BASE, RestAuth.BEARER, secret="tok"),
            lambda r: r.headers["authorization"] == "Bearer tok",
        ),
        (
            RestSource(BASE, RestAuth.API_KEY, secret="k", api_key_name="X-Clave"),
            lambda r: r.headers["x-clave"] == "k",
        ),
        (
            RestSource(BASE, RestAuth.API_KEY, secret="k", api_key_name="key", api_key_in="query"),
            lambda r: r.url.params["key"] == "k",
        ),
    ],
)
def test_autenticacion(source: RestSource, comprobar: Callable[[httpx2.Request], bool]) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert comprobar(request)
        return httpx2.Response(200, json=[{"a": 1}])

    assert _run(handler, {}, source=source).num_rows == 1


def test_oauth2_client_credentials_y_renovacion_del_token() -> None:
    tokens: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/token":
            assert (
                request.headers["authorization"] == "Basic " + base64.b64encode(b"cid:sec").decode()
            )
            assert b"grant_type=client_credentials" in request.content
            assert b"scope=datos" in request.content
            tokens.append(f"t{len(tokens) + 1}")
            return httpx2.Response(200, json={"access_token": tokens[-1], "token_type": "bearer"})
        # El primer token «caduca»: la fuente responde 401 y se pide otro.
        if request.headers["authorization"] == "Bearer t1":
            return httpx2.Response(401)
        assert request.headers["authorization"] == "Bearer t2"
        return httpx2.Response(200, json=[{"a": 1}])

    source = RestSource(
        BASE,
        RestAuth.OAUTH2,
        username="cid",
        secret="sec",
        token_url="https://api.ejemplo.test/token",
        scope="datos",
    )
    assert _run(handler, {}, source=source).num_rows == 1
    assert tokens == ["t1", "t2"]


def _paginas(n: int, tam: int) -> list[list[dict[str, int]]]:
    return [[{"id": p * tam + i} for i in range(tam)] for p in range(n)] + [[]]


def test_paginacion_por_pagina_con_tamano() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        pagina, tam = int(request.url.params["p"]), int(request.url.params["n"])
        ids = list(range((pagina - 1) * tam, min(pagina * tam, 25)))
        return httpx2.Response(200, json={"resultados": [{"id": i} for i in ids]})

    tabla = _run(
        handler,
        {
            "records_path": "resultados",
            "pagination": {"type": "page", "page_param": "p", "size_param": "n", "page_size": 10},
        },
    )
    assert tabla.column("id").to_pylist() == list(range(25))


def test_paginacion_por_desplazamiento_y_limite_de_filas() -> None:
    pedidas: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        offset = int(request.url.params["offset"])
        pedidas.append(offset)
        return httpx2.Response(200, json=[{"id": offset + i} for i in range(10)])

    tabla = _run(handler, {"pagination": {"type": "offset", "page_size": 10}}, max_rows=25)
    assert tabla.num_rows == 25
    assert _truncated(tabla)
    assert pedidas == [0, 10, 20]


def test_paginacion_por_cursor() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        cursor = request.url.params.get("after")
        siguiente = {None: "b", "b": "c", "c": None}[cursor]
        return httpx2.Response(
            200, json={"items": [{"c": cursor or "a"}], "meta": {"next": siguiente}}
        )

    tabla = _run(
        handler,
        {
            "records_path": "items",
            "pagination": {"type": "cursor", "cursor_param": "after", "cursor_path": "meta.next"},
        },
    )
    assert tabla.column("c").to_pylist() == ["a", "b", "c"]


def test_paginacion_por_url_siguiente_y_cabecera_link() -> None:
    def con_url(request: httpx2.Request) -> httpx2.Response:
        n = int(request.url.params.get("pag", "1"))
        siguiente = f"{BASE}/datos?pag={n + 1}" if n < 3 else None
        return httpx2.Response(200, json={"items": [{"n": n}], "next": siguiente})

    tabla = _run(
        con_url,
        {
            "path": "datos",
            "records_path": "items",
            "pagination": {"type": "next_url", "next_url_path": "next"},
        },
    )
    assert tabla.column("n").to_pylist() == [1, 2, 3]

    def con_link(request: httpx2.Request) -> httpx2.Response:
        n = int(request.url.params.get("pag", "1"))
        headers = {"Link": f'<{BASE}/datos?pag={n + 1}>; rel="next"'} if n < 2 else {}
        return httpx2.Response(200, json=[{"n": n}], headers=headers)

    tabla = _run(con_link, {"path": "datos", "pagination": {"type": "link_header"}})
    assert tabla.column("n").to_pylist() == [1, 2]


def test_no_se_siguen_url_de_otro_servidor() -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"items": [{"n": 1}], "next": "https://otro.test/robar"})

    with pytest.raises(RestError, match="otro servidor"):
        _run(
            handler,
            {"records_path": "items", "pagination": {"type": "next_url", "next_url_path": "next"}},
        )


def test_maximo_de_paginas_marca_el_resultado_como_cortado() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=[{"p": request.url.params["page"]}])

    tabla = _run(handler, {"pagination": {"type": "page", "max_pages": 3}})
    assert tabla.num_rows == 3
    assert _truncated(tabla)


def test_csv_y_excel() -> None:
    def csv_handler(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200, content="\ufeffprovincia;importe;n\nValencia;1.5;3\nAlicante;;4\n".encode()
        )

    tabla = _run(csv_handler, {"format": "csv", "csv_delimiter": ";"})
    assert tabla.schema.field("importe").type == pa.float64()
    assert tabla.schema.field("n").type == pa.int64()
    assert tabla.to_pylist()[1] == {"provincia": "Alicante", "importe": None, "n": 4}

    libro = openpyxl.Workbook()
    hoja = libro.active
    assert hoja is not None
    hoja.title = "Datos"
    hoja.append(["fecha", "total"])
    hoja.append([dt.datetime(2026, 1, 1), 10])
    buffer = io.BytesIO()
    libro.save(buffer)

    def xlsx_handler(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=buffer.getvalue())

    tabla = _run(xlsx_handler, {"format": "xlsx", "sheet": "Datos"})
    assert tabla.to_pylist() == [{"fecha": dt.datetime(2026, 1, 1, tzinfo=dt.UTC), "total": 10}]
    with pytest.raises(RestError, match="hoja «Otra»"):
        _run(xlsx_handler, {"format": "xlsx", "sheet": "Otra"})


def test_post_con_cuerpo_y_parametros_con_tipo() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.method == "POST"
        assert json.loads(request.content) == {
            "desde": "2026-01-01",
            "ids": [1, 2],
            "texto": "año 2026",
        }
        assert request.headers["x-ejercicio"] == "2026"
        return httpx2.Response(200, json=[])

    tabla = _run(
        handler,
        {
            "method": "POST",
            "headers": {"X-Ejercicio": "{anio}"},
            "body": {"desde": "{desde}", "ids": "{ids}", "texto": "año {anio}"},
        },
        {"desde": dt.date(2026, 1, 1), "ids": [1, 2], "anio": 2026},
    )
    assert tabla.num_rows == 0


def test_errores_de_la_fuente_se_explican() -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, text="token no válido")

    with pytest.raises(RestError, match=r"401.*credenciales.*token no válido"):
        _run(handler, {})

    def no_json(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, text="<html>")

    with pytest.raises(RestError, match="no es JSON"):
        _run(no_json, {})

    def sin_lista(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"data": 3})

    with pytest.raises(RestError, match="no es una lista"):
        _run(sin_lista, {"records_path": "data"})


def test_parametros_en_la_peticion() -> None:
    assert render("/a/{x}/b", {"x": "1 2/3"}, encode=True) == "/a/1%202%2F3/b"
    assert render("{{literal}} {x}", {"x": dt.date(2026, 1, 2)}) == "{literal} 2026-01-02"
    with pytest.raises(RestError, match="«y» no está definido"):
        render("{y}", {})
    peticion = RestRequest.model_validate(
        {"path": "/v/{a}", "query": {"q": "{b}"}, "body": {"x": ["{c}"]}}
    )
    assert peticion.placeholders() == {"a", "b", "c"}
    with pytest.raises(RestError, match="no es válida"):
        parse_request('{"path": "https://otro.test/x"}')


def test_probar_la_fuente() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/estado"
        return httpx2.Response(204)

    assert check(RestSource(BASE), "estado", transport=httpx2.MockTransport(handler)) == 204
