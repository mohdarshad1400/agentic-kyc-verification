.PHONY: install lint format test run up down

install:
	pip install -e ".[dev]"

lint:
	ruff check . && ruff format --check .

format:
	ruff check --fix . && ruff format .

test:
	pytest -q

run:
	uvicorn kyc_pipeline.api.main:app --reload

up:
	docker compose up --build

down:
	docker compose down
