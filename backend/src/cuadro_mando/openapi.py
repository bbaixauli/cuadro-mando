"""Exporta el esquema OpenAPI sin arrancar el servidor ni conectar a servicios.

``cuadro-mando-openapi [fichero]`` (por defecto, a la salida estándar). Lo usa el frontend para
generar su cliente tipado.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from cuadro_mando.config import Environment, Settings
from cuadro_mando.main import create_app


def openapi_schema() -> dict[str, Any]:
    settings = Settings(_env_file=None, environment=Environment.TEST)  # type: ignore[call-arg]
    return create_app(settings).openapi()


def main() -> None:
    content = json.dumps(openapi_schema(), indent=2, ensure_ascii=False) + "\n"
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(content, encoding="utf-8")
    else:
        sys.stdout.write(content)


if __name__ == "__main__":
    main()
