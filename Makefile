.DEFAULT_GOAL := help

.PHONY: help install backend frontend \
        test test-backend test-frontend \
        lint format format-check typecheck \
        build migrate diagrams check

help:
	@echo "make install       Install dependencies"
	@echo "make backend       Start backend"
	@echo "make frontend      Start frontend"
	@echo "make test          Run all tests"
	@echo "make test-backend  Run backend tests"
	@echo "make test-frontend Run frontend tests"
	@echo "make lint          Run linters"
	@echo "make format        Format Python code"
	@echo "make format-check  Check Python formatting"
	@echo "make typecheck     Run Python type checking"
	@echo "make build         Build frontend"
	@echo "make migrate       Apply database migrations"
	@echo "make diagrams      Generate PlantUML diagrams"
	@echo "make check         Verify entire project"

install:
	cd backend && uv sync --locked
	cd frontend && npm ci

backend:
	cd backend && uv run --locked uvicorn giftcard.main:app --reload

frontend:
	cd frontend && npm run dev

test: test-backend test-frontend

test-backend:
	cd backend && uv run --locked pytest

test-frontend:
	cd frontend && npm run test

lint:
	cd backend && uv run --locked ruff check .
	cd frontend && npm run lint

format:
	cd backend && uv run --locked ruff format .

format-check:
	cd backend && uv run --locked ruff format --check .

typecheck:
	cd backend && uv run --locked mypy src

build:
	cd frontend && npm run build

migrate:
	cd backend && uv run --locked alembic upgrade head

diagrams:
	find docs/diagrams -name '*.puml' \
		-exec plantuml -tpdf {} +

check: test lint format-check typecheck build
