# 17. Deployment and DevOps

> **Chapter status.** Written through Phase 9 (2026-11-21). **Implemented and verified:** the
> local setup from a clean clone (§17.2, reproduced end to end), the Docker images and
> `docker-compose.yml` (§17.6, **verified in CI only**: the development machine has no Docker),
> and GitHub Actions CI on a private repository (§17.6). **Planned:** what a production deployment
> would still need (§17.7). Nothing here claims a production deployment. There has been none.

## 17.1 The environment as it actually is

The development machine shapes these choices, so it is stated first (`07` §1, ADR-0012): Ubuntu
on x86-64, **no Docker, no root**, system Python 3.10, ROS Humble installed (it injects
Python 3.10 packages through `PYTHONPATH`), a nearly full `/home` partition, a Windows NTFS drive
mounted at `/mnt/d`, and an RTX 3050 GPU with 4 GB VRAM.

Resulting layout:

| What | Where | Why |
|---|---|---|
| Interpreter, PostgreSQL binaries, virtualenv, package caches, future model files | `/mnt/d/flowops-ai-store` (`FLOWOPS_STORE`) | Large and rebuildable; `/home` has too little space |
| PostgreSQL data directory | `~/flowops-ai/.pgdata` (ext4) | PostgreSQL refuses to start unless its data directory has `0700` permissions, which NTFS cannot store |
| Repository | `~/flowops-ai` | Source of truth, in git |
| Secrets | `~/flowops-ai/.env`, mode 600, git-ignored | Never committed |

`scripts/env.sh` sets everything up when sourced: `MAMBA_ROOT_PREFIX`, uv's project environment
and cache on the D: drive, `UV_PYTHON_DOWNLOADS=never` (use the micromamba Python, never download
one), caches for npm/HuggingFace/fastembed/Ollama on the D: drive, `PGDATA`, `PGHOST`, `PGPORT=5433`,
`PATH`, and **`unset PYTHONPATH`**, which removes the ROS leak that otherwise breaks pytest plugin
collection.

**Operational warning recorded in `PROGRESS.md`:** if Windows Fast Startup or hibernation is
enabled, writing to the NTFS drive from Linux can corrupt data. Fast Startup should be disabled.

## 17.2 From a fresh clone to a running API (Implemented, local path; reproduced from a clean clone)

```bash
git clone git@github.com:aryangandhi001/flowops-ai.git && cd flowops-ai   # private repository
cp .env.example .env && chmod 600 .env   # set the two DB passwords and a >=32-char JWT secret
export FLOWOPS_STORE=$HOME/flowops-store # optional: where large rebuildable files go
source scripts/env.sh                    # toolchain on PATH, PYTHONPATH unset
make bootstrap                           # micromamba env from environment.yml, uv sync, npm ci
make db-init                             # initdb, local config, roles, dev + test databases
make migrate seed                        # alembic upgrade head (owner role); policies + base world
make check                               # ruff, import contracts, mypy, pytest, dashboard checks
FLOWOPS_FROZEN_NOW=2026-10-20T10:00:00+00:00 make run-api   # :8000; frozen seed clock for demos
make frontend-dev                        # dashboard on :5173
```

`environment.yml` pins the native toolchain installed by micromamba from conda-forge: Python
3.12.16, PostgreSQL 16.15, pgvector 0.7.4 and uv 0.13.7. Python packages come from `uv.lock`
(`uv sync --frozen --all-extras`), npm packages from `package-lock.json` (`npm ci`).

**How this was verified (Phase 9).** The repository was cloned into an empty directory and the
README was followed with a fresh store, a fresh PostgreSQL data directory and port 5434. Only
`micromamba` and Node 22 were on `PATH`, the two prerequisites the README names. The first three
attempts each found a real gap, fixed before the next attempt:

1. **Nothing installed `uv`.** On the development machine it sat in the old store's `bin`, so
   the old instructions silently depended on it. Now `environment.yml` installs it.
2. **A long clone path broke PostgreSQL.** Its Unix socket lives in `PGDATA`, and the socket path
   (115 bytes) exceeded the 107-byte limit; `pg_ctl` said only "could not start server".
   `scripts/db.sh` now checks the length and suggests `export PGDATA=$HOME/flowops-pgdata`.
3. **mypy could not find `anthropic`.** The development venv had the optional extra installed; a
   plain `uv sync --frozen` does not. CI failed on the same line. Bootstrap, CI and the image now
   use `--all-extras`.

This is what "setup instructions tested from a clean clone" is for: each of these would have
stopped the first person to try.

`make help` lists the targets: `db-up`, `db-down`, `migrate`, `migrate-test`, `seed`, `seed-test`,
`test`, `lint`, `typecheck`, `check`, `run-api`. Every recipe sources `scripts/env.sh` first, so
`make` works from a plain shell. The Makefile uses `bash -euo pipefail`, so any failing step stops
the recipe.

## 17.3 Database deployment (local)

`scripts/db.sh` manages a user-space PostgreSQL:

| Command | Does |
|---|---|
| `init` | `initdb` with the owner as bootstrap superuser, UTF-8, `C.UTF-8` locale, **trust on the Unix socket, scram-sha-256 on TCP**; appends local settings (port 5433, localhost only, socket in `$PGDATA`, 128 MB shared buffers, log queries slower than 500 ms); creates roles and databases |
| `roles` | Idempotently creates `flowops_app_role` (NOLOGIN) and `flowops_app` (LOGIN, no superuser/createdb/createrole, member of the group); creates the dev and test databases; safe to re-run |
| `start` / `stop` / `status` | `pg_ctl` lifecycle; log in `$PGDATA/server.log` |
| `psql` | Opens psql on the dev database as the owner over the socket |

The application always connects over TCP with a password (scram-sha-256). Socket trust is a local
convenience for the owner's administrative commands only. The owner password is written to a
temporary file for `initdb --pwfile` and removed when the function returns (a `trap … RETURN`).
The app password goes to `psql` as a variable, so it never appears in the process list.

## 17.4 Configuration and secrets

All runtime configuration is environment variables prefixed `FLOWOPS_` (Chapter 3 §3.6), read by
`pydantic-settings`. `.env.example` documents every variable with safe placeholders:
`FLOWOPS_ENV`, the database host/port/names, owner and app users and passwords, the JWT secret and
TTL, and the LLM provider, model, base URL, key, timeout and retries.

| Rule | How it is enforced |
|---|---|
| Secrets never in git | `.env` and `.env.*` in `.gitignore` (except `.env.example`) |
| Secrets never in logs or reprs | `SecretStr`; the redaction processor (**Tested**) |
| Weak JWT secret impossible | Startup validation, ≥ 32 characters (**Tested**) |
| Placeholders cannot be used for DB passwords | `scripts/db.sh` refuses values starting with `change-me` |
| No secret ever reaches the frontend | The dashboard holds only the user's short-lived token (sessionStorage); images bake in no secrets |
| Compose refuses to start without secrets | `${FLOWOPS_DB_OWNER_PASSWORD:?…}` etc. in `docker-compose.yml` |
| CI credentials | Throwaway, CI-only values for databases that exist for one job; no real secrets are needed |

**Environment modes:** `dev` (default; docs and dev-token available), `test` (set by the test suite
before any import; uses the test database), `prod` (docs and dev-token return 404). No production
deployment exists. `prod` mode exists so the production behaviour of those endpoints is tested.

## 17.5 Automated testing as the quality gate (Implemented)

`make check` = `ruff check backend` + seven import-linter contracts + `mypy backend/app` (strict,
140 files) + `pytest -q` (1,130 cases) + the dashboard's `tsc`, Vitest (17) and production build.
CI runs the same steps on every pull request (§17.6). The suite rebuilds the test database from the real migration and seeds it at the start of
each session (Chapter 3 §3.17). Phase gates in `08` require their exit-criteria tests to pass
before the next phase starts. Phase 2's gate evidence is listed in `docs/PROGRESS.md`.

## 17.6 Containers and CI (Implemented; the Docker path is verified in CI only)

**Images.**

- `backend/Dockerfile`, built from the repository root: a builder stage copies uv 0.13.7 and installs the
  locked dependencies (`uv sync --frozen --no-dev --all-extras --no-install-project`). The
  runtime stage is `python:3.12-slim` with a non-root user (uid 10001), the virtualenv, the
  application source, the migrations, and the data the app reads at run time (`config/`,
  `benchmark/datasets`, `scenarios`, `reports`). One image runs as `migrate`, `api` and `worker`.
- `frontend/Dockerfile`: Node 22 builds the bundle; `nginx:1.27-alpine` serves it, proxies
  `/api` to `api:8000` (one origin, as the Vite proxy does in development), falls back to
  `index.html` for client-side routes, and caches hashed assets for a year.

**Compose** (`docker-compose.yml`): `db` (`pgvector/pgvector:pg16`, named volume, health check)
→ `migrate` (one-shot: `alembic upgrade head`, Config C checkpoint tables, seed; must exit 0)
→ `api` (health check on `/readyz`) and `worker` → `frontend` on :8080. The database init script
`docker/initdb/01-app-role.sh` creates the restricted app role, its group role and the test database.
The **same script** runs as a CI step, so compose, CI and `scripts/db.sh` set up identical roles
(ADR-0014). Secrets come from `.env`; compose refuses to start if a required one is missing.

**CI** (`.github/workflows/ci.yml`, on every pull request and push to `main`):

| Job | Steps |
|---|---|
| backend | pgvector service container → init script → `uv sync --frozen --all-extras` → ruff → import contracts → `mypy --strict` → pytest (live-LLM tests skipped) |
| frontend | `npm ci` → `tsc` → Vitest → `vite build` |
| docker | write a CI-only `.env` → `docker compose up --build --wait` → `scripts/ui_smoke.py` through nginx :8080 (frozen seed clock) → logs on failure → `down --volumes` |

**Bugs caught before the first push:** compose passes an unset `${FLOWOPS_FROZEN_NOW:-}` as an
empty string, which would have failed date parsing (Settings now treats "" as unset). Workflow-level
`env:` would have leaked `FLOWOPS_ENV=test` into the docker job's shell, and compose prefers shell
variables over `.env`, so the stack would have run in test mode against the test database. The
variables moved to the backend job.

**First CI run (2026-11-21, PR #1).** frontend ✓ (24 s). **docker ✓ (1 min 3 s)**: images built,
`migrate` exited 0, `api`, `worker` and `frontend` healthy, **smoke 29/29** through nginx. This is
the first time the Docker path ever ran. backend ✗: the missing optional extra (§17.2, item 3).
**Second CI run, after the fix: all green** (run 44919276559): backend ✓ in 1 min 53 s (ruff,
7 contracts kept, mypy clean, **1,130 passed**, 7 live-LLM skipped), frontend ✓ in 23 s (17
passed, build), docker ✓ in 1 min 6 s (**29/29**). That meets Phase 9's exit criteria: CI green on
GitHub, the local path reproduced from a clean clone, the Docker path reproduced in CI.

**Not done:** the handbook build in CI (pandoc plus headless Chromium). It is built locally with
`make handbook`, and a CI job for it was planned but not added.

## 17.7 What a production deployment would still need (Planned, not part of the MVP)

- **Real authentication** (OIDC with an identity provider, MFA) instead of development tokens.
- **TLS termination** and a proper ingress in front of nginx and the API.
- **Secrets from a secret manager**, injected at run time; rotation for the database and JWT keys.
- **Per-user rate limiting**, and connection pooling (PgBouncer) if workers multiply.
- **Managed PostgreSQL with pgvector**, continuous WAL archiving and base backups for point-in-time
  recovery, and regular restore drills. The append-only audit log makes recovery auditable, but it
  is not a backup.
- **Monitoring and alerting** on top of what exists: `/healthz`, `/readyz`, JSON logs with
  `request_id`/`run_id`, and `/metrics/summary` (Phase 7). OpenTelemetry export is `STRETCH`.
- **Image hygiene**: pinned base-image digests, vulnerability scanning, signed images.

## 17.8 Common problems and fixes

| Problem | Cause | Fix |
|---|---|---|
| pytest fails during plugin collection with Python 3.10 paths | ROS `PYTHONPATH` | `source scripts/env.sh` or use `make` |
| `initdb`/`postgres` refuses the data directory | Data directory on NTFS (no 0700) | Keep `PGDATA` on ext4 (default) |
| `connection refused` on 5433 | Server not running | `make db-up`; check `$PGDATA/server.log` |
| `password authentication failed` | `.env` passwords differ from the roles | `scripts/db.sh roles` (re-applies the app password) |
| Disk full during installs | `/home` nearly full | Caches live on `FLOWOPS_STORE`; check `df -h` |
| API starts but `/readyz` is 503 | Migration not applied | `make migrate` |
| `pg_ctl: could not start server`; log says the socket path is too long | Repository cloned into a deep directory; the socket lives in `PGDATA` (limit 107 bytes) | `export PGDATA=$HOME/flowops-pgdata` before `source scripts/env.sh` (`db.sh` now says so) |
| mypy: cannot find module `anthropic` | Optional extra not installed | `uv sync --frozen --all-extras` (what `make bootstrap` runs) |
| `docker compose up` stops with "set FLOWOPS_…" | A required secret is missing from `.env` | Set it; compose will not start without it |
| A demo refund is "outside the return window" | The seed world is dated 2026-10-20 | `FLOWOPS_FROZEN_NOW=2026-10-20T10:00:00+00:00` (dev only) |

## 17.9 Interview questions for this chapter

1. *How would you deploy this to production?* Honestly: it has not been deployed. The planned path
   is one image run as `api` and `worker`, PostgreSQL with pgvector as a managed service,
   migrations as a pre-deploy job using owner credentials, the app using the restricted role,
   readiness gating traffic on the migration revision, and secrets from a secret manager. Real
   authentication and rate limiting come first.
2. *Why do migrations use different credentials than the app?* Least privilege. The app cannot
   alter or drop schema objects, delete rows or edit the audit log, so a compromised app process
   is limited to what the business logic could do anyway.
3. *How do you keep local and CI environments consistent without Docker locally?* Pin the native
   toolchain (`environment.yml`), lock Python and npm dependencies, share the database init script
   between compose and CI, run the same checks in both, and verify the Docker path in CI because it
   cannot run locally.
4. *What is the difference between backups and an audit log?* An audit log records what happened.
   A backup lets you restore state after loss or corruption. You need both. Here only the audit log
   exists.
5. *Why test the setup instructions from a clean clone?* Your own machine hides dependencies: a
   tool installed months ago, an optional extra in the venv. Here a clean clone found three, each
   of which would have stopped the first new developer.
6. *Your CI passed the Docker job on the first run. How do you know it tested something?* The job
   builds both images, waits for health checks, and runs the same end-to-end smoke as the local
   check: sign-in, every list, a refund from submission through approval to a verified payout, and
   the audit chain. 29 checks, any of which fails the job.
7. *Why does one script create the database roles for compose, CI and local setup?* So the
   privilege boundary the tests rely on (the app role cannot delete or edit audit rows) is the same
   everywhere; three hand-written copies would drift.

