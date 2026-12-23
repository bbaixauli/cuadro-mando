.PHONY: install lint format typecheck check test test-unit test-integration test-integration-oracle test-frontend test-e2e
.PHONY: docs docs-config docs-check docs-capturas api-client docker-build up up-oracle down test-compose test-compose-oracle test-proxy test-crlf

install:
	cd backend && uv sync
	cd frontend && npm ci
	cd e2e && npm ci

lint:
	cd backend && uv run ruff check .
	cd frontend && npm run lint

format:
	cd backend && uv run ruff format . && uv run ruff check --fix .
	cd frontend && npm run format
	cd e2e && npm run format

typecheck:
	cd backend && uv run mypy
	cd frontend && npm run typecheck
	cd e2e && npm run typecheck

check: lint typecheck docs-check
	cd backend && uv run ruff format --check .
	cd frontend && npm run format:check
	cd e2e && npm run format:check

test: test-unit test-frontend test-integration test-e2e

test-unit:
	cd backend && uv run pytest -m unit --cov --cov-report=term

test-integration:
	cd backend && uv run pytest -m integration --internal-db=postgres

test-integration-oracle:
	cd backend && uv run pytest -m integration --internal-db=oracle

test-frontend:
	cd frontend && npm test

test-e2e:
	cd e2e && npm test

# --- Documentación ---
# Regenera lo generado desde el código: referencia de configuración y catálogo de errores
docs: docs-config
	cd backend && uv run cuadro-mando-diag --catalog > ../docs/errores-conocidos.md

docs-config:
	cd backend && uv run python -m cuadro_mando.config_reference ../docs/configuracion.md

# Capturas de la documentación (docs/img) con Playwright, contra un stack limpio
docs-capturas:
	CAPTURAS=1 E2E_ARGS="--project=capturas" deploy/tests/prueba-compose.sh

# Enlaces internos de los *.md (ficheros y anclas)
docs-check:
	python3 tools/comprobar_enlaces.py

# Regenera el cliente tipado del frontend a partir del OpenAPI del backend
api-client:
	cd frontend && npm run api:generate

# --- Docker (con Podman: export DOCKER_HOST=unix:///run/user/$UID/podman/podman.sock) ---
docker-build:
	docker compose build

up:
	docker compose up -d --build --wait

up-oracle:
	docker compose -f compose.yaml -f compose.oracle.yaml up -d --build --wait

down:
	docker compose -f compose.yaml -f compose.oracle.yaml down

test-compose:
	deploy/tests/prueba-compose.sh

test-compose-oracle:
	deploy/tests/prueba-compose.sh oracle

# Imagen del backend construida desde un clon de Windows (finales de línea CRLF)
test-crlf:
	deploy/tests/prueba-crlf.sh

# CONTAINER_CLI=podman si buildx no permite --network host (p. ej. buildx sobre Podman)
test-proxy:
	deploy/tests/prueba-proxy-ca.sh
