"""Servidor LiteLLM simulado: responde a ``/v1/chat/completions`` y guarda las peticiones.

Sirve también de proxy HTTP: una petición con URL absoluta (``POST http://otro/…``) se
atiende igual y queda registrada con esa URL, así se comprueba que el cliente usa el proxy.
"""

from __future__ import annotations

import json
import ssl
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from tests.support.tls import ServerCert


@dataclass
class Recorded:
    path: str
    headers: dict[str, str]
    body: Any


@dataclass
class Planned:
    status: int
    body: Any
    delay: float = 0


def completion(
    content: str,
    *,
    model: str = "modelo-de-pruebas",
    prompt_tokens: int = 12,
    completion_tokens: int = 3,
    finish_reason: str = "stop",
) -> dict[str, Any]:
    return {
        "id": "chatcmpl-prueba",
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


@dataclass
class FakeLlm:
    url: str
    requests: list[Recorded] = field(default_factory=list)
    planned: deque[Planned] = field(default_factory=deque)
    models: list[str] = field(default_factory=lambda: ["general", "sql-coder", "modelo-de-pruebas"])
    """Modelos de ``GET /v1/models``."""
    planned_get: deque[Planned] = field(default_factory=deque)
    model_info: list[dict[str, Any]] | None = None
    """Respuesta de ``GET /model/info`` (LiteLLM); ``None``: 404, como una API de OpenAI."""
    key_info: dict[str, Any] | None = None
    """Respuesta de ``GET /key/info`` (LiteLLM); ``None``: 404."""

    def reply(self, body: Any, *, status: int = 200, delay: float = 0) -> None:
        """Programa la próxima respuesta (después, ``completion("OK")``)."""
        self.planned.append(Planned(status, body, delay))

    def reply_get(self, body: Any, *, status: int = 200, delay: float = 0) -> None:
        """Programa la próxima respuesta a un GET (después, la lista de ``models``)."""
        self.planned_get.append(Planned(status, body, delay))

    def next(self) -> Planned:
        return self.planned.popleft() if self.planned else Planned(200, completion("OK"))

    @property
    def last(self) -> Recorded:
        return self.requests[-1]


@contextmanager
def fake_llm(tls: ServerCert | None = None) -> Iterator[FakeLlm]:
    state: FakeLlm

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def do_GET(self) -> None:
            state.requests.append(Recorded(self.path, dict(self.headers.items()), None))
            litellm = {"/model/info": state.model_info, "/key/info": state.key_info}
            path = self.path.split("?")[0]
            if path in litellm:
                found = litellm[path]
                key = "data" if path == "/model/info" else "info"
                self._answer(
                    Planned(404, {"detail": "Not Found"})
                    if found is None
                    else Planned(200, {key: found})
                )
                return
            planned = (
                state.planned_get.popleft()
                if state.planned_get
                else Planned(200, {"object": "list", "data": [{"id": m} for m in state.models]})
            )
            self._answer(planned)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length)
            try:
                body: Any = json.loads(raw)
            except ValueError:
                body = raw.decode(errors="replace")
            state.requests.append(Recorded(self.path, dict(self.headers.items()), body))
            self._answer(state.next())

        def _answer(self, planned: Planned) -> None:
            if planned.delay:
                time.sleep(planned.delay)
            data = (
                planned.body.encode()
                if isinstance(planned.body, str)
                else json.dumps(planned.body).encode()
            )
            try:
                self.send_response(planned.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass  # el cliente se cansó de esperar

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    scheme = "http"
    if tls is not None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tls.cert_file, tls.key_file)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        scheme = "https"
    state = FakeLlm(url=f"{scheme}://localhost:{server.server_address[1]}")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
