"""Healthcheck del contenedor: ``python -m cuadro_mando.healthcheck``.

Consulta ``/health/live`` en local sin pasar por el proxy HTTP aunque haya ``HTTP_PROXY`` definido.
"""

from __future__ import annotations

import os
import sys
import urllib.request


def check(port: int, timeout: float = 3.0) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health/live", timeout=timeout) as response:
            return bool(response.status == 200)  # noqa: PLR2004
    except OSError:
        return False


def main() -> None:
    port = int(os.environ.get("CM_API__PORT", "8000"))
    sys.exit(0 if check(port) else 1)


if __name__ == "__main__":
    main()
