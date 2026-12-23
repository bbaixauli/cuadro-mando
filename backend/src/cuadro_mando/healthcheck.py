"""Healthcheck del contenedor: ``python -m cuadro_mando.healthcheck``.

Consulta ``/health/live`` en local sin pasar por el proxy HTTP aunque haya ``HTTP_PROXY`` definido.
Con ``--heartbeat <fichero>`` (workers y planificador) comprueba que el latido es reciente.
"""

from __future__ import annotations

import os
import sys
import time
import urllib.request
from pathlib import Path

HEARTBEAT_MAX_AGE = 60


def check(port: int, timeout: float = 3.0) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health/live", timeout=timeout) as response:
            return bool(response.status == 200)  # noqa: PLR2004
    except OSError:
        return False


def check_heartbeat(path: Path, max_age: float = HEARTBEAT_MAX_AGE) -> bool:
    try:
        return time.time() - path.stat().st_mtime < max_age
    except OSError:
        return False


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--heartbeat":  # noqa: PLR2004
        sys.exit(0 if check_heartbeat(Path(sys.argv[2])) else 1)
    port = int(os.environ.get("CM_API__PORT", "8000"))
    sys.exit(0 if check(port) else 1)


if __name__ == "__main__":
    main()
