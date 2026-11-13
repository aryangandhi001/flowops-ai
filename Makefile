# FlowOps AI developer tasks. Every recipe sources scripts/env.sh first (toolchain on PATH,
# ROS PYTHONPATH unset), so `make <target>` works from a plain shell.
SHELL := /bin/bash
.SHELLFLAGS := -euo pipefail -c
ENV := source scripts/env.sh &&

.PHONY: help db-up db-down migrate migrate-test seed seed-test test lint typecheck check run-api run-worker handbook

help:  ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-13s %s\n", $$1, $$2}'

db-up:  ## Start local PostgreSQL
	@scripts/db.sh start

db-down:  ## Stop local PostgreSQL
	@scripts/db.sh stop

migrate:  ## Upgrade the dev database to head (owner role)
	@$(ENV) alembic upgrade head

migrate-test:  ## Upgrade the test database to head (tests also rebuild it themselves)
	@$(ENV) alembic -x test=1 upgrade head

seed:  ## Load policies + base world into the dev database (idempotent)
	@$(ENV) cd backend && python -m app.seed

seed-test:  ## Same, into the test database
	@$(ENV) cd backend && python -m app.seed --test

test:  ## Run the test suite (rebuilds and seeds the test database)
	@$(ENV) pytest -q

lint:  ## Ruff
	@$(ENV) ruff check backend

typecheck:  ## mypy --strict on the application package
	@$(ENV) mypy backend/app

check: lint typecheck test  ## Everything CI will run

run-api:  ## Dev server with reload on http://localhost:8000 (docs at /docs)
	@$(ENV) cd backend && uvicorn app.main:create_app --factory --reload --port 8000

run-worker:  ## Outbox dispatcher + stuck-payout reconciler loop
	@$(ENV) cd backend && python -m app.worker

handbook:  ## Regenerate reference appendices and build the handbook (PDF, DOCX, MD)
	@$(ENV) python scripts/handbook/generate_reference.py && python scripts/handbook/build.py
