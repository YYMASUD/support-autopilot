.PHONY: install run test lint format demo docker

install:
	python3 -m venv .venv
	.venv/bin/pip install -e ".[dev]"

run:
	.venv/bin/uvicorn app.main:app --reload

test:
	.venv/bin/pytest -q --cov=app --cov-report=term-missing

lint:
	.venv/bin/ruff check app tests
	.venv/bin/ruff format --check app tests

format:
	.venv/bin/ruff format app tests
	.venv/bin/ruff check --fix app tests

demo:
	.venv/bin/python scripts/demo.py

docker:
	docker compose up --build
