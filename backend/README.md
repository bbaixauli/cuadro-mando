# Backend

API (FastAPI), workers y scheduler de la aplicación.

## Requisitos

- [uv](https://docs.astral.sh/uv/)
- Python 3.13 (uv lo instala si no está disponible)

## Uso

```bash
uv sync                    # instala dependencias (incluye grupo dev)
uv run ruff check .        # lint
uv run ruff format .       # formato
uv run mypy                # tipos
```

El código vive en `src/cuadro_mando/` y las pruebas en `tests/`.
