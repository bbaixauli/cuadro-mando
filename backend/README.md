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
