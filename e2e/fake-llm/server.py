"""LiteLLM simulado para las pruebas E2E (solo biblioteca estándar).

Responde a ``POST /v1/chat/completions`` de forma determinista según el caso de uso
(cabecera ``X-Cuadro-Mando-Use-Case``):

- ``sql``: cuenta las filas de la primera tabla del esquema que recibe como contexto.
- ``dashboard``: un KPI con el número de filas y una tabla con las columnas del primer dataset.
- ``analysis``: un resumen con las filas visibles; «FUGA» si recibe algo marcado como SECRETO
  (las pruebas lo ponen en columnas enmascaradas).
- ``test`` y el resto: «OK».

``GET /v1/models`` lista el modelo de las pruebas (``e2e``) y ``GET /health`` sirve para el
healthcheck del contenedor.

También hace de fuente REST para las pruebas de #38: ``GET /rest/ventas?anio=&page=&size=``
devuelve ``{"data": [...]}`` paginado y pide ``Authorization: Bearer e2e-token``.
"""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

PORT = 4000
FIRST_TABLE = re.compile(r"^(\S+\.\S+) \((?:tabla|vista)\)", re.MULTILINE)
FIRST_DATASET = re.compile(r"^Dataset (\d+): (.+)$", re.MULTILINE)
COLUMN = re.compile(r"^  (\S+) \(", re.MULTILINE)
REST_TOKEN = "e2e-token"  # noqa: S105 (secreto ficticio de las pruebas)
VENTAS = [
    {"provincia": p, "anio": a, "importe": i}
    for a, filas in {
        2025: [("Valencia", 1200.5), ("Alicante", 830.0), ("Castellón", 410.25)],
        2026: [("Valencia", 1310.0), ("Alicante", 905.75), ("Castellón", 455.0)],
    }.items()
    for p, i in filas
]


def _sql_reply(messages: list[dict[str, Any]]) -> str:
    context = messages[-1]["content"] if messages else ""
    match = FIRST_TABLE.search(context)
    table = match.group(1) if match else "dual"
    return json.dumps(
        {
            "sql": f"SELECT count(*) AS total\nFROM {table}",
            "explanation": f"Cuenta las filas de {table}.",
        }
    )


def _dashboard_reply(messages: list[dict[str, Any]]) -> str:
    context = messages[1]["content"] if len(messages) > 1 else ""
    match = FIRST_DATASET.search(context)
    if not match:
        return "{}"
    dataset_id, name = int(match.group(1)), match.group(2)
    rest = context[match.end() :].split("\n\n", 1)[0]
    columns = COLUMN.findall(rest)[:6]
    spec = {
        "version": 1,
        "components": [
            {
                "id": "filas",
                "type": "kpi",
                "title": "Filas",
                "position": {"x": 0, "y": 0, "w": 3, "h": 2},
                "data": {"dataset_id": dataset_id, "measures": [{"func": "count"}]},
            },
            {
                "id": "detalle",
                "type": "table",
                "title": "Detalle",
                "position": {"x": 0, "y": 2, "w": 12, "h": 5},
                "data": {"dataset_id": dataset_id, "columns": columns, "limit": 100},
            },
        ],
        "filters": [],
    }
    return json.dumps(
        {
            "name": f"Resumen de {name}",
            "description": f"Filas y detalle de {name}.",
            "explanation": "Un indicador con el número de filas y una tabla con el detalle.",
            "spec": spec,
        }
    )


VISIBLE_ROWS = re.compile(r"Filas visibles para el usuario: (\S+)\.")


def _analysis_reply(messages: list[dict[str, Any]]) -> str:
    context = messages[-1]["content"] if messages else ""
    if "SECRETO" in context:
        return "FUGA: han llegado datos enmascarados."
    match = VISIBLE_ROWS.search(context)
    rows = match.group(1) if match else "?"
    return f"## Resumen\n\nEl dataset tiene **{rows} filas** visibles.\n\n- Sin datos enmascarados."


def _content(use_case: str, body: dict[str, Any]) -> str:
    if use_case == "sql":
        return _sql_reply(body.get("messages", []))
    if use_case == "dashboard":
        return _dashboard_reply(body.get("messages", []))
    if use_case == "analysis":
        return _analysis_reply(body.get("messages", []))
    return "OK"


_MODELS = {
    "e2e": {"max_input_tokens": 128_000, "max_output_tokens": 8_192},
    "e2e-grande": {"max_input_tokens": 1_000_000, "max_output_tokens": 32_000},
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 (firma de la clase base)
        pass

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _ventas(self) -> None:
        if self.headers.get("Authorization") != f"Bearer {REST_TOKEN}":
            self._send(401, {"error": "token no válido"})
            return
        args = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        rows = [r for r in VENTAS if "anio" not in args or str(r["anio"]) == args["anio"]]
        page, size = int(args.get("page", "1")), int(args.get("size", "100"))
        self._send(200, {"data": rows[(page - 1) * size : page * size], "total": len(rows)})

    def do_GET(self) -> None:
        if urlsplit(self.path).path == "/rest/ventas":
            self._ventas()
        elif self.path.rstrip("/") == "/v1/models":
            data = [{"id": m, "object": "model"} for m in _MODELS]
            self._send(200, {"object": "list", "data": data})
        elif self.path.rstrip("/") == "/model/info":
            # Como LiteLLM: límites de cada modelo, para el selector de la configuración.
            self._send(
                200,
                {"data": [{"model_name": m, "model_info": info} for m, info in _MODELS.items()]},
            )
        else:
            self._send(200, {"status": "ok"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        content = _content(self.headers.get("X-Cuadro-Mando-Use-Case", ""), body)
        self._send(
            200,
            {
                "id": "chatcmpl-e2e",
                "object": "chat.completion",
                "model": f"{body.get('model', 'e2e')}-simulado",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "total_tokens": 120,
                },
            },
        )


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()  # noqa: S104 (contenedor de pruebas)
