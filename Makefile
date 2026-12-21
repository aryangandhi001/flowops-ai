# FlowOps AI developer tasks. Every recipe sources scripts/env.sh first (toolchain on PATH,
# ROS PYTHONPATH unset), so `make <target>` works from a plain shell.
SHELL := /bin/bash
.SHELLFLAGS := -euo pipefail -c
ENV := source scripts/env.sh &&
# Where `make handbook` also drops a copy for the owner (override: make handbook HANDBOOK_EXPORT_DIR=...)
HANDBOOK_EXPORT_DIR ?= $(HOME)/Downloads/FlowOps-Handbook
# Learning experiments: separate uv project and venv (experiments/pyproject.toml); never imported by the app
EXP := $(ENV) export UV_PROJECT_ENVIRONMENT="$$FLOWOPS_STORE/venv-experiments" &&
EXP_PY = "$$FLOWOPS_STORE/venv-experiments/bin/python"

.PHONY: help db-up db-down migrate migrate-test seed seed-test test lint typecheck scan check run-api run-worker llm-up llm-down ingest-policies eval-retrieval test-live exp-sync exp-tokens exp-langchain exp-transformer exp-trace handbook bench-validate bench-dev bench-manifest

help:  ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-13s %s\n", $$1, $$2}'

bootstrap:  ## First-time setup: micromamba env (Python, PostgreSQL, pgvector), uv deps, npm deps
	@$(ENV) test -x "$$FLOWOPS_CONDA_ENV/bin/python3.12" || micromamba create -y -p "$$FLOWOPS_CONDA_ENV" -f environment.yml
	@$(ENV) uv sync --frozen --all-extras   # extras: the optional Anthropic SDK (type-checked, tested)
	@$(ENV) cd frontend && npm ci --no-audit --no-fund

db-init:  ## First-time database: cluster in $$PGDATA, roles, dev + test databases (reads .env)
	@$(ENV) scripts/db.sh init

db-up:  ## Start local PostgreSQL
	@scripts/db.sh start

db-down:  ## Stop local PostgreSQL
	@scripts/db.sh stop

migrate:  ## Upgrade the dev database to head and set up Config C checkpoint tables (owner role)
	@$(ENV) alembic upgrade head && cd backend && python -m app.workflows.config_c.checkpoint --setup

migrate-test:  ## Upgrade the test database to head (tests also rebuild it themselves)
	@$(ENV) alembic -x test=1 upgrade head && cd backend && python -m app.workflows.config_c.checkpoint --setup --test

seed:  ## Load policies + base world into the dev database (idempotent)
	@$(ENV) cd backend && python -m app.seed

seed-test:  ## Same, into the test database
	@$(ENV) cd backend && python -m app.seed --test

test:  ## Run the test suite (rebuilds and seeds the test database)
	@$(ENV) pytest -q

lint:  ## Ruff + module boundaries (import-linter contracts in pyproject.toml)
	@$(ENV) ruff check backend
	@$(ENV) cd backend && lint-imports --config ../pyproject.toml

typecheck:  ## mypy --strict on the application package
	@$(ENV) mypy backend/app

scan:  ## Static security scan of the Python code (bandit, as in CI's security job)
	@$(ENV) uvx bandit==1.9.4 -q -c pyproject.toml -b .bandit-baseline.json -r backend/app backend/migrations scripts

check: lint typecheck test frontend-check  ## Everything CI will run (backend + dashboard)

run-api:  ## Dev server with reload on http://localhost:8000 (docs at /docs)
	@$(ENV) cd backend && uvicorn app.main:create_app --factory --reload --port 8000

run-worker:  ## Outbox dispatcher + stuck-payout reconciler loop
	@$(ENV) cd backend && python -m app.worker

llm-up:  ## Start the local Ollama server (127.0.0.1:11434)
	@scripts/llm.sh start

llm-down:  ## Stop the local Ollama server
	@scripts/llm.sh stop

ingest-policies:  ## Load policy prose into the dev DB and embed it (needs llm-up)
	@$(ENV) cd backend && python -m app.retrieval.ingest --embed

eval-retrieval:  ## Retrieval metrics (FTS / vector / hybrid) on the labelled set; writes a report
	@$(ENV) cd backend && python -m app.retrieval.evaluate --write

bench-validate:  ## FlowOps-Bench: schema + reference replay of every scenario (one DB per scenario)
	@$(ENV) cd backend && python -m app.evaluation.cli validate

bench-dev:  ## FlowOps-Bench: Config A on the dev split; writes benchmark/reports/<date>-A-dev.{json,md}
	@$(ENV) cd backend && python -m app.evaluation.cli run --config A --split dev -k 1

bench-manifest:  ## FlowOps-Bench: check the frozen held-out manifest
	@$(ENV) cd backend && python -m app.evaluation.cli manifest --check

test-live:  ## Budgeted live LLM smoke test (local model by default)
	@$(ENV) cd backend && python -m pytest tests/test_live_llm.py tests/test_live_workflows.py -m live_llm -s -q

exp-sync:  ## Create/refresh the experiments venv (separate lock; not an app dependency)
	@$(EXP) cd experiments && uv sync --frozen

exp-tokens:  ## Tokenization experiment -> experiments/tokenization/results.md (uses llm-up if running)
	@$(EXP) $(EXP_PY) experiments/tokenization/count_tokens.py

exp-langchain:  ## LangChain primitives (offline) then live comparison (needs llm-up)
	@$(EXP) $(EXP_PY) experiments/langchain/primitives.py && $(EXP_PY) experiments/langchain/live_compare.py

exp-transformer:  ## One attention head + sampling in NumPy -> experiments/transformer/results.md
	@$(EXP) $(EXP_PY) experiments/transformer/attention_toy.py

exp-trace:  ## Trace live LLM calls and their llm_calls rows (rolled back) -> experiments/llm_trace/results.md
	@$(EXP) $(EXP_PY) experiments/llm_trace/trace_calls.py

handbook:  ## Build the three handbook volumes: Start Here, Technical Handbook, Reference (PDF/DOCX/MD)
	@$(ENV) python scripts/handbook/generate_reference.py && python scripts/handbook/build.py
	@mkdir -p "$(HANDBOOK_EXPORT_DIR)" && cp -p docs/handbook/FlowOps_AI_Start_Here.pdf docs/handbook/FlowOps_AI_Technical_Handbook.{pdf,docx,md} docs/handbook/FlowOps_AI_Reference.pdf "$(HANDBOOK_EXPORT_DIR)/" && echo "  copied to $(HANDBOOK_EXPORT_DIR)"

# --- frontend (Phase 8) ---------------------------------------------------------------------------
FRONTEND := cd frontend &&

frontend-install:  ## Install the dashboard's npm packages (cache on D:)
	@$(ENV) $(FRONTEND) npm ci --no-audit --no-fund

frontend-types:  ## Regenerate frontend/src/api/schema.ts from the backend's OpenAPI document
	@$(ENV) cd backend && python -c "import json; from app.main import create_app; print(json.dumps(create_app().openapi(), indent=1, sort_keys=True))" > ../frontend/openapi.json
	@$(ENV) $(FRONTEND) npm run --silent types

frontend-dev:  ## Dashboard dev server on :5173 (proxies /api to :8000; start make run-api first)
	@$(ENV) $(FRONTEND) npm run dev

frontend-check:  ## Type-check, test and build the dashboard
	@$(ENV) $(FRONTEND) npm run --silent typecheck && npm test --silent && npm run --silent build

