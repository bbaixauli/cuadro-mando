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

## Ejecución

```bash
CM_ENVIRONMENT=development CM_LOG_FORMAT=console uv run cuadro-mando-api
# o con recarga automática:
uv run uvicorn --factory cuadro_mando.main:create_app --reload
```

| Ruta | Descripción |
|---|---|
| `/health/live` | El proceso responde |
| `/health/ready` | BBDD interna y Redis disponibles (503 si alguna falla) |
| `/api/v1/…` | API pública versionada |
| `/api/v1/openapi.json` | Esquema OpenAPI |
| `/api/v1/docs` | Documentación interactiva (desactivada en producción) |

Convenciones de la API:

- Errores con formato común `{"error": {"code", "message", "detail", "request_id"}}`. Para errores de
  negocio lanza `AppError` o sus subclases (`NotFoundError`, `ConflictError`, `ForbiddenError`).
- Cada petición tiene un `X-Request-ID` (se respeta el recibido si es válido) que aparece en todos los logs.
- Endpoints que usan la BBDD interna: declarados con `def` (síncronos) y la dependencia `SessionDep`.

## Configuración

Variables de entorno con prefijo `CM_` (anidadas con `__`); también se lee un fichero `.env`.

| Variable | Por defecto | Descripción |
|---|---|---|
| `CM_ENVIRONMENT` | `production` | `development`, `test` o `production` |
| `CM_LOG_LEVEL` | `INFO` | Nivel de log |
| `CM_LOG_FORMAT` | `json` | `json` o `console` |
| `CM_API__HOST` / `CM_API__PORT` | `0.0.0.0` / `8000` | Dirección de escucha |
| `CM_API__WORKERS` | `1` | Procesos de uvicorn |
| `CM_API__ROOT_PATH` | | Subruta si se publica tras un proxy inverso |
| `CM_REDIS__URL` | `redis://localhost:6379/0` | Redis |
| `CM_DATABASE__*` | | BBDD interna, ver [docs/bbdd-interna.md](../docs/bbdd-interna.md) |

## BBDD interna

PostgreSQL u Oracle ≥ 19c, configurada con `CM_DATABASE__URL`. Las reglas de portabilidad de modelos y
migraciones están en [docs/bbdd-interna.md](../docs/bbdd-interna.md).

```bash
uv run cuadro-mando-db upgrade                          # aplica migraciones
uv run alembic revision --autogenerate -m "descripción"   # nueva migración
```

## Pruebas

```bash
uv run pytest -m unit                          # unitarias (sin servicios externos)
uv run pytest -m integration                   # integración con contenedores (BBDD interna PostgreSQL)
uv run pytest -m integration --internal-db=oracle
uv run pytest -m "integration and not slow"    # sin Oracle
uv run pytest --cov                            # con cobertura
```

- `tests/unit/` y `tests/integration/` se marcan automáticamente como `unit` / `integration`.
- Los servicios (PostgreSQL, MariaDB, Oracle Free, Redis, OpenLDAP con TLS) se levantan con
  [testcontainers](https://testcontainers-python.readthedocs.io/) solo si alguna prueba los usa, una vez por sesión.
  Fixtures: `postgres_db`, `mariadb_db`, `oracle_db`, `internal_db`, `redis_url`, `ldap_server`
  (ver [tests/conftest.py](tests/conftest.py)).
- Cada servicio se puede sustituir por uno existente con variables `TEST_*_URL`, por ejemplo para probar contra
  un Oracle 19c real (ver [tests/support/containers.py](tests/support/containers.py)).
- `tests/support/tls.py` genera una CA autofirmada y certificados de servidor para probar conexiones TLS.
- Sin Docker, si existe el socket de Podman del usuario (`/run/user/$UID/podman/podman.sock`) se usa
  automáticamente.
