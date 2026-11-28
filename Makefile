.PHONY: test lint typecheck build up down migrate load-fixture

test:
	uv run pytest -q
	pnpm test

lint:
	uv run ruff check .

typecheck:
	uv run mypy packages apps/api
	pnpm typecheck

build:
	pnpm build

up:
	docker compose up -d --build

down:
	docker compose down -v

migrate:
	docker compose exec api alembic upgrade head

load-fixture:
	docker compose exec api python -m scripts.load_fixture fixtures/district_v1
