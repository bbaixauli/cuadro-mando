.PHONY: install lint format typecheck check test test-unit test-integration test-integration-oracle test-frontend test-e2e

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

check: lint typecheck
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
