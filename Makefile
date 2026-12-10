.PHONY: install run test lint format demo docker eval migrate

install:
	python3 -m venv .venv
	.venv/bin/pip install -e ".[dev]"

run:
	.venv/bin/uvicorn app.main:app --reload

test:
	.venv/bin/pytest -q --cov=app --cov-report=term-missing

eval:
	.venv/bin/python scripts/evaluate.py --min-precision 0.95

migrate:
	.venv/bin/alembic upgrade head

migration:
	.venv/bin/alembic revision --autogenerate -m "$(m)"

lint:
	.venv/bin/ruff check app tests scripts migrations
	.venv/bin/ruff format --check app tests scripts migrations

format:
	.venv/bin/ruff format app tests
	.venv/bin/ruff check --fix app tests

demo:
	.venv/bin/python scripts/demo.py

docker:
	docker compose up --build
