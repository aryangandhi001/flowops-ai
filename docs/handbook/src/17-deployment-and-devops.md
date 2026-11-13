# 17. Deployment and DevOps

> **Chapter status.** Written for what exists: the local development environment, database
> provisioning, migrations, seeding, configuration and secrets, and the automated checks
> (**Implemented**; the commands below were run on the development machine). Docker,
> CI/CD, production configuration, monitoring and backup are **Planned** (Phase 9) and labelled
> separately. Nothing here claims a production deployment. There has been none.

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

## 17.2 From a fresh clone to a running API (Implemented, local path)

```bash
cd ~/flowops-ai
cp .env.example .env && chmod 600 .env   # then set the two DB passwords and a >=32-char JWT secret
source scripts/env.sh                    # toolchain on PATH, PYTHONPATH unset
uv sync                                  # install locked dependencies into the store venv
scripts/db.sh init                       # initdb, local config, roles, dev + test databases
make migrate                             # alembic upgrade head (owner role)
make seed                                # policies + base world (idempotent)
make check                               # ruff + mypy --strict + 172 tests
make run-api                             # http://localhost:8000, docs at /docs
```

(Installing micromamba and creating its environment with Python 3.12, PostgreSQL 16 and pgvector
is a one-time step described in ADR-0012. A scripted bootstrap is part of Phase 9's "setup
instructions tested from a clean clone".)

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
| No secret ever reaches the frontend | Design rule; the frontend does not exist yet |
| CI secrets | GitHub Actions secrets (Planned) |

**Environment modes:** `dev` (default; docs and dev-token available), `test` (set by the test suite
before any import; uses the test database), `prod` (docs and dev-token return 404). No production
deployment exists. `prod` mode exists so the production behaviour of those endpoints is tested.

## 17.5 Automated testing as the quality gate (Implemented)

`make check` = `ruff check backend` + `mypy backend/app` (strict, 35 files) + `pytest -q` (172
cases). The suite rebuilds the test database from the real migration and seeds it at the start of
each session (Chapter 3 §3.17). Phase gates in `08` require their exit-criteria tests to pass
before the next phase starts. Phase 2's gate evidence is listed in `docs/PROGRESS.md`.

## 17.6 Planned: containers, CI/CD, production configuration (Phase 9)

These are designs, **not** implemented and **not** runnable on the development machine:

- **Dockerfile** (multi-stage: build dependencies, then a slim runtime image), one image used for
  both the `api` and `worker` roles.
- **`docker-compose.yml`**: `postgres` (with pgvector, on a named volume), `api`, `worker`,
  `frontend`. Migrations run as a one-off job with the owner credentials before `api` starts.
- **GitHub Actions**: ruff, mypy, import-linter, pytest with a PostgreSQL service container,
  frontend type-check and build, the handbook build. CI must be green before merge.
- **Production configuration** a real deployment would need beyond this project: real
  authentication (OIDC), TLS termination, secrets from a secret manager, per-user rate limiting,
  connection pooling (PgBouncer) if workers multiply, JSON access logs, alerting.
- **Monitoring**: `/healthz` and `/readyz` for orchestrator probes (implemented); a
  `/metrics/summary` endpoint (Phase 7); optional OpenTelemetry export (`STRETCH`).
- **Backup and recovery**: not implemented. A real deployment would use continuous WAL archiving
  with base backups (point-in-time recovery) and regular restore drills. The append-only audit log
  and never-deleted financial records make logical recovery auditable, but they are not backups.

## 17.7 Common problems and fixes

| Problem | Cause | Fix |
|---|---|---|
| pytest fails during plugin collection with Python 3.10 paths | ROS `PYTHONPATH` | `source scripts/env.sh` or use `make` |
| `initdb`/`postgres` refuses the data directory | Data directory on NTFS (no 0700) | Keep `PGDATA` on ext4 (default) |
| `connection refused` on 5433 | Server not running | `make db-up`; check `$PGDATA/server.log` |
| `password authentication failed` | `.env` passwords differ from the roles | `scripts/db.sh roles` (re-applies the app password) |
| Disk full during installs | `/home` nearly full | Caches live on `FLOWOPS_STORE`; check `df -h` |
| API starts but `/readyz` is 503 | Migration not applied | `make migrate` |

## 17.8 Interview questions for this chapter

1. *How would you deploy this to production?* Honestly: it has not been deployed. The planned path
   is one image run as `api` and `worker`, PostgreSQL with pgvector as a managed service,
   migrations as a pre-deploy job using owner credentials, the app using the restricted role,
   readiness gating traffic on the migration revision, and secrets from a secret manager. Real
   authentication and rate limiting come first.
2. *Why do migrations use different credentials than the app?* Least privilege. The app cannot
   alter or drop schema objects, delete rows or edit the audit log, so a compromised app process
   is limited to what the business logic could do anyway.
3. *How do you keep local and CI environments consistent without Docker locally?* Pin the
   PostgreSQL major version, lock Python dependencies with uv, run the same test suite in both, and
   label the Docker path as untested locally.
4. *What is the difference between backups and an audit log?* An audit log records what happened.
   A backup lets you restore state after loss or corruption. You need both. Here only the audit log
   exists.
