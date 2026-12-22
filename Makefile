.PHONY: install lint format typecheck check

install:
	cd backend && uv sync
	cd frontend && npm ci

lint:
	cd backend && uv run ruff check .
	cd frontend && npm run lint

format:
	cd backend && uv run ruff format . && uv run ruff check --fix .
	cd frontend && npm run format

typecheck:
	cd backend && uv run mypy
	cd frontend && npm run typecheck

check: lint typecheck
	cd backend && uv run ruff format --check .
	cd frontend && npm run format:check
