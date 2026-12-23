"""LiteLLM simulado para las pruebas E2E (solo biblioteca estándar).

Responde a ``POST /v1/chat/completions`` de forma determinista según el caso de uso
(cabecera ``X-Cuadro-Mando-Use-Case``):

- ``sql``: cuenta las filas de la primera tabla del esquema que recibe como contexto.
- ``test`` y el resto: «OK».

``GET /health`` sirve para el healthcheck del contenedor.
"""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PORT = 4000
FIRST_TABLE = re.compile(r"^(\S+\.\S+) \((?:tabla|vista)\)", re.MULTILINE)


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


def _content(use_case: str, body: dict[str, Any]) -> str:
    if use_case == "sql":
        return _sql_reply(body.get("messages", []))
    return "OK"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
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
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
            },
        )


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()  # noqa: S104
