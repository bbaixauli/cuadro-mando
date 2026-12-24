"""Servicio REST simulado que recibe los envíos: guarda cada petición y responde lo programado.

``POST /token`` da un token OAuth2 (``client_credentials``, con el usuario y la contraseña de
``CLIENT``). El resto de rutas responde, por orden, lo programado con ``reply`` y, si no hay nada,
201 (200 a los GET).
"""

from __future__ import annotations

import base64
import json
import ssl
import threading
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs

from tests.support.tls import ServerCert

CLIENT = ("cliente", "secreto-oauth")
TOKEN = "token-de-pruebas"


@dataclass
class Received:
    method: str
    path: str
    headers: dict[str, str]
    body: bytes


@dataclass
class Receiver:
    url: str
    requests: list[Received] = field(default_factory=list)
    planned: deque[tuple[str | None, int, Any]] = field(default_factory=deque)
    tokens: int = 0

    def reply(self, status: int, body: Any = None, *, path: str | None = None) -> None:
        """Programa una respuesta: a la siguiente petición o a la siguiente a ``path``."""
        self.planned.append((path, status, body))

    def take(self, path: str) -> tuple[int, Any] | None:
        for item in self.planned:
            if item[0] in {None, path}:
                self.planned.remove(item)
                return item[1], item[2]
        return None

    @property
    def last(self) -> Received:
        return self.requests[-1]


@contextmanager
def receiver(tls: ServerCert | None = None) -> Iterator[Receiver]:
    state: Receiver

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def _read(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(length) if length else b""

        def _token(self, body: bytes) -> None:
            expected = base64.b64encode(":".join(CLIENT).encode()).decode()
            form = parse_qs(body.decode())
            if self.headers.get("Authorization") != f"Basic {expected}" or form.get(
                "grant_type"
            ) != ["client_credentials"]:
                self._answer(401, {"error": "invalid_client"})
                return
            state.tokens += 1
            self._answer(200, {"access_token": TOKEN, "token_type": "Bearer"})

        def _handle(self) -> None:
            body = self._read()
            if self.command == "POST" and self.path == "/token":
                self._token(body)
                return
            state.requests.append(
                Received(self.command, self.path, dict(self.headers.items()), body)
            )
            planned = state.take(self.path.split("?")[0])
            if planned:
                self._answer(*planned)
            else:
                self._answer(200 if self.command == "GET" else 201, {"ok": True})

        do_GET = do_POST = do_PUT = _handle  # noqa: N815

        def _answer(self, status: int, body: Any) -> None:
            data = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    scheme = "http"
    if tls is not None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tls.cert_file, tls.key_file)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        scheme = "https"
    state = Receiver(url=f"{scheme}://localhost:{server.server_address[1]}")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
