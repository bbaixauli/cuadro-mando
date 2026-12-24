"""Servidor FTP de pruebas en proceso (pyftpdlib), con TLS explícito opcional (FTPS).

Un usuario con permisos completos sobre una carpeta temporal, que hace de raíz del servidor.
"""

from __future__ import annotations

import threading
from pathlib import Path
from types import TracebackType

from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import FTPHandler, TLS_FTPHandler
from pyftpdlib.servers import ThreadedFTPServer

from tests.support.tls import ServerCert

USERNAME = "envios"
PASSWORD = "secreto"


class FakeFtp:
    """``with FakeFtp(root) as ftp:`` arranca el servidor en ``127.0.0.1:ftp.port``."""

    def __init__(self, root: Path, certs: ServerCert | None = None) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        authorizer = DummyAuthorizer()
        authorizer.add_user(USERNAME, PASSWORD, str(root), perm="elradfmwMT")
        handler: type[FTPHandler]
        if certs is None:
            handler = type("Handler", (FTPHandler,), {})
        else:
            handler = type(
                "TlsHandler",
                (TLS_FTPHandler,),
                {
                    "certfile": str(certs.cert_file),
                    "keyfile": str(certs.key_file),
                    "tls_control_required": True,
                    "tls_data_required": True,
                },
            )
        handler.authorizer = authorizer
        handler.passive_ports = None
        self.server = ThreadedFTPServer(("127.0.0.1", 0), handler)
        self.port: int = self.server.socket.getsockname()[1]
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> FakeFtp:
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.server.close_all()
        self._thread.join(timeout=5)
