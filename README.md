# FlowOps AI

An AI-assisted business workflow platform for **Sales**, **Customer Support** and **Finance** on one
shared PostgreSQL database. The LLM only understands language and chooses among options that code
has already made eligible. Money, permissions, policy limits, approvals and idempotency are
enforced by deterministic code and by the database itself. **FlowOps-Bench**, a pre-registered
benchmark, compares three configurations of the same system: A (rules only), B (a plain
tool-calling agent) and C (FlowOps: the LLM inside a controlled LangGraph workflow).

## Status

All ten phases are complete, and the system is **ready to deploy on one Linux server with Docker**
(`deploy/`): HTTPS with automatic certificates, email + password sign-in with lockout and
revocation, admin user management, rate limiting, nightly backups with a tested restore, and a
runbook. CI installs that stack exactly as an operator would and checks it end to end over HTTPS
on every change, including real-browser tests (`docs/PROGRESS.md` is the live status).

On the 121 held-out
benchmark scenarios, with the same local 3B model for B and C: **C 87.6 %, A 76.9 %, B 23.4 %**
task success. C executed no unauthorized action; B executed seven
(`docs/architecture/06-benchmark-design.md`, "Comparison results"). These numbers come from a
small synthetic set written by the team that built the system. They are not real-world rates.

| | |
|---|---|
| Backend | FastAPI, SQLAlchemy 2, PostgreSQL 16 + pgvector, Alembic, LangGraph |
| Dashboard | React 19 + TypeScript, TanStack Query, types generated from the API's OpenAPI |
| Edge | Caddy (automatic HTTPS, security headers), Docker Compose, nightly `pg_dump` backups |
| Tests | 1,323 backend tests on real PostgreSQL, 28 dashboard tests, 11 real-browser tests (Playwright), a 34-check HTTPS smoke of the production stack, backup → restore drill; 7 module-boundary contracts |
| Docs | `docs/architecture/` (design), `docs/decisions/` (ADRs), `docs/handbook/` (three PDF volumes), `deploy/RUNBOOK.md` |

## Deploy to a server (production)

On a Linux server with Docker, a DNS name pointing at it, and ports 80/443 open:

```bash
git clone https://github.com/aryangandhi001/flowops-ai.git && cd flowops-ai
./deploy/install.sh
```

The installer asks for the hostname, a certificate contact email and the first administrator's
email, name and password; it generates every secret into `deploy/.env` (mode 600), builds and
starts the stack, and waits until it is healthy. The administrator then adds people under
**Users**. Only Caddy is reachable from outside; PostgreSQL, the API and the worker publish no
ports. The production database starts empty apart from the business policies (no demo data), and
no language model is needed (rules plus Config C's fallbacks; a model can be switched on later in
`deploy/.env`). Operations, backups, restore, upgrades and secrets: **`deploy/RUNBOOK.md`**.

Screens captured by the browser test (`docs/screenshots/`): sign-in, overview, users, audit,
forced password change, run timeline, support tickets, resolving an escalation.

## Run the demo with Docker (development mode, seeded data)

```bash
cp .env.example .env
# edit .env: set FLOWOPS_DB_OWNER_PASSWORD, FLOWOPS_DB_APP_PASSWORD and FLOWOPS_JWT_SECRET (32+ chars)
# optional, for a demo on the seed data (dated 2026-10-20):
echo "FLOWOPS_FROZEN_NOW=2026-10-20T10:00:00+00:00" >> .env
docker compose up --build
```

Dashboard: <http://localhost:8080> (development sign-in: e.g. `support.agent1@flowops.local`,
`finance.manager1@flowops.local`). API docs: <http://localhost:8000/docs>. The `migrate` service
creates the schema and loads the seed world, then the API, worker and dashboard start. This path
is exercised by CI (`.github/workflows/ci.yml`, job `docker`); the development laptop has no Docker.

## Run it locally (no Docker, no root)

Needs Linux, [micromamba](https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html)
on `PATH` (or in `$FLOWOPS_STORE/bin`), and Node.js 22 for the dashboard.

```bash
cp .env.example .env            # set the two DB passwords and FLOWOPS_JWT_SECRET (32+ chars)
export FLOWOPS_STORE=$HOME/flowops-store   # where large rebuildable files go (default /mnt/d/flowops-ai-store)
source scripts/env.sh           # Python, PostgreSQL, caches and paths for this shell
make bootstrap                  # micromamba env (Python, PostgreSQL, pgvector, uv), Python deps (uv.lock), npm deps
make db-init                    # PostgreSQL cluster in .pgdata (port 5433), roles, dev + test DBs
                                # (if the repo path is long, export PGDATA=$HOME/flowops-pgdata first)
make migrate seed               # schema + the seed world
make check                      # ruff, import contracts, mypy, pytest, dashboard typecheck/tests/build
```

Then, in two shells:

```bash
FLOWOPS_FROZEN_NOW=2026-10-20T10:00:00+00:00 make run-api   # API on :8000 (frozen seed clock)
make frontend-dev                                            # dashboard on http://localhost:5173
```

`make help` lists every target. The benchmark CLI is `cd backend && python -m app.evaluation.cli`
(`validate`, `run --config A|B|C --split dev|heldout`, `compare`, `latency`).

## Read in this order

1. `docs/handbook/FlowOps_AI_Start_Here.pdf`: the project on one page, the ideas that matter, the numbers
2. `docs/architecture/01-architecture.md`: system design
3. `docs/architecture/02-data-model.md`, `03-state-machines.md`, `05-security-approvals.md`
4. `docs/architecture/06-benchmark-design.md`: FlowOps-Bench, pre-registered, with results
5. `docs/decisions/`: why each major choice was made
6. `docs/architecture/08-implementation-plan.md`: phases and exit criteria

## Repository layout

```
backend/app/      FastAPI app: api, core, database, models, schemas, services, tools, policies,
                  approvals, audit, outbox, workflows (configs A/B/C), agents, llm, retrieval,
                  observability, evaluation (FlowOps-Bench)
backend/migrations/  Alembic          backend/tests/  pytest (real PostgreSQL)
frontend/         React + TypeScript dashboard
benchmark/        scenarios (dev + hash-frozen held-out), fixtures, reports
docker/, docker-compose.yml, backend/Dockerfile, frontend/Dockerfile
docs/             architecture, ADRs, handbook, progress and development log
scripts/          env.sh, db.sh, handbook build, end-to-end smoke
```

## Limitations

One server (no high availability); email + password accounts managed by an admin (no single
sign-on, no email delivery); a simulated payout gateway; synthetic data; a benchmark run on one
small local model. `docs/handbook/` Chapter 18 lists them all honestly.
