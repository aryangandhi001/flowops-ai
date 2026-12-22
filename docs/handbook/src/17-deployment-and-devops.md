# 17. Deployment and DevOps

> **Chapter status.** Updated 2026-11-22 (production-readiness pass). **Implemented and
> verified:** the local setup from a clean clone (§17.2), the development Docker images and
> `docker-compose.yml` (§17.6), GitHub Actions CI (§17.6), and the **production stack**
> `deploy/` (§17.7): Caddy with automatic HTTPS, hardened containers, password sign-in, rate limits,
> nightly backups with a tested restore, an installer and a runbook. The production stack is
> **verified in CI on every change** (install, HTTPS smoke 34 checks, real-browser tests, backup →
> restore drill). It has not yet been installed on a real server with a public domain: that needs
> the owner's server and DNS name, and is one command (`./deploy/install.sh`).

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
191 files) + `pytest -q` (1,856 cases on 2026-12-22; 1,130 at Phase 9) + the dashboard's `tsc`, Vitest (54) and
production build.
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

**Handbook in CI (added 2026-11-22).** Job `handbook` builds the three volumes from scratch with
pinned pandoc (3.14) and Mermaid (11.4.1), regenerates the database and test appendices from a
migrated database, requires the QA step to report 0 problems, and opens the DOCX in LibreOffice
(it must render to at least 150 pages with all 22 chapter headings; locally it renders to 279).
Five CI jobs now run on every push: backend, frontend, docker (development compose), production
and handbook.

## 17.7 Production deployment (Implemented; verified in CI on every change)

**Owner decisions (2026-11-21 21:29):** one Linux server with Docker; email + password sign-in; no
language model at first (rules and Config C's rule fallbacks, switchable in `deploy/.env`).

```text
internet ──80/443──> caddy ──/api/*──> api (uvicorn, 2 workers) ──> db (PostgreSQL 16 + pgvector)
                       └── dashboard files                worker ─────┘   backup (nightly) ─┘
```

| Concern | What `deploy/` does | Where |
|---|---|---|
| Exposure | Only Caddy publishes ports (80, 443 tcp/udp). `db` and `backup` sit on an `internal: true` network (no route to or from the internet); `api` and `worker` also join an outbound network for a future LLM provider. CI asserts the published ports are exactly 80 and 443 | `deploy/compose.yaml` |
| TLS | Caddy obtains and renews certificates automatically (Let's Encrypt/ZeroSSL; its internal CA for `localhost` in CI); HTTP → HTTPS redirect; HTTP/3 | `deploy/Caddyfile` |
| Headers | HSTS, a strict Content-Security-Policy (`default-src 'self'`, no inline script or style), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`, no `Server` header; request bodies capped at 1 MB. The browser test fails on any CSP violation | `deploy/Caddyfile`, `frontend/e2e/` |
| Client IP | Caddy trusts no proxy, so it overwrites `X-Forwarded-For` with the real address; uvicorn `--proxy-headers` reads it (only Caddy can reach the API). The rate limiter keys on it | §14.9 |
| Containers | `api` and `worker` read-only root filesystems with a `/tmp` tmpfs, all Linux capabilities dropped, `no-new-privileges`, non-root user; bounded logs (5 × 10 MB per service) | `deploy/compose.yaml` |
| Configuration | `deploy/install.sh` writes `deploy/.env` (mode 600) with secrets from `openssl rand`; production settings refuse placeholder secrets (`change-me`) and the scripted LLM at start-up | `app/core/config.py` |
| Data | `migrate` runs on every start: Alembic, checkpoint tables, and `seed --policies-only` (business policies and the `system` account; **no demo world**). Accounts come from the first-admin prompt and the Users page | `app/seed/` |
| Backups | `backup` service: `pg_dump -Fc` daily at `FLOWOPS_BACKUP_TIME`, archive listing check, files root-only, 14-day rotation, prunes old rate-limit rows (as the owner; the app role cannot delete). `backup.sh verify` restores a dump into a scratch database and checks it | `deploy/backup.sh` |
| Restore | `deploy/restore.sh FILE`: confirm, stop api + worker, drop and restore the database, re-run migrations, start, wait healthy | `deploy/restore.sh` |
| Overload and outages (Phase 11) | Caddy retries a restarting API for 5 s, answers `503 SERVICE_UNAVAILABLE` (problem+json, `Retry-After`) when it stays down, `413` over 1 MB, a branded page for other errors, and turns uvicorn's plain 503 (`--limit-concurrency 200`) into problem+json; the API's concurrency guard, pool and statement timeouts (§13.12). Capacity measured with `scripts/load_test.py` | `deploy/Caddyfile`, RUNBOOK §10 |
| Releases (Phase 11) | Version (1.2.0 since Phase 13) in `/healthz` and the user menu; `CHANGELOG.md`; upgrades and rollbacks by release tag (RUNBOOK §7); Dependabot; CI job `security` (pip-audit, npm audit, Trivy on both images) | `.github/` |
| Refund payouts (Phase 12) | `FLOWOPS_PAYOUT_MODE=manual`: finance pays from the bank and records the UTR; a production server refuses the simulator (§11.8) | `deploy/compose.yaml`, RUNBOOK §11 |
| Email (Phase 12) | `FLOWOPS_SMTP_*` from `deploy/.env` (examples for Zoho Mail, Google Workspace, Amazon SES, Brevo); `FLOWOPS_PUBLIC_URL=https://<domain>` for links; without SMTP the server runs and System health says so (§13.14) | `deploy/env.example`, RUNBOOK §12 |
| Alerts and monitoring (Phase 12) | Worker heartbeat, checks every minute, emails to admins, optional Slack-compatible webhook, healthchecks.io pings for the server and the backup; `backup.sh` records each result in `system_heartbeats` (§13.13) | `app/health/`, RUNBOOK §13 |
| Forgot password (Phase 12) | Email link, 30 min, single use; offered only when SMTP is configured (§14.10) | RUNBOOK §14 |
| Two-step sign-in (Phase 13) | TOTP required for admins, finance managers and sales managers; `FLOWOPS_MFA_KEY` (installer-generated, added to existing installs on re-run) (§14.11) | RUNBOOK §15 |
| Off-site copies (Phase 13) | `offsite` service: each backup encrypted on the server and copied to S3-compatible storage, checked, pruned; `restore.sh --from-offsite` (§13.15) | `deploy/offsite.sh`, RUNBOOK §16 |
| Retention and erasure (Phase 13) | Nightly clean-up of old free text after the backup; admins erase a contact on request; business records and the audit trail kept (§14.12) | migration 0009, RUNBOOK §17 |
| Operations | Install, first day (users, catalog, customers), logs, health, backups off the server, restore, upgrades, secret rotation, enabling a model, capacity and overload, payouts, email, alerts, forgotten passwords, and what the deployment does not do | `deploy/RUNBOOK.md` |

**How it is verified (CI job `production`, every push).** The runner installs with
`./deploy/install.sh` non-interactively (domain `localhost`), checks `deploy/.env` is mode 600 and
only 80/443 are published, copies Caddy's root certificate out so TLS is *verified*, then runs
`scripts/prod_smoke.py`: 34 checks over HTTPS (redirect, five security headers, no `Server` header,
API/DB/admin ports closed, dev sign-in absent, wrong password refused, admin sign-in, a new user
forced to change a temporary password and the old token revoked, role-limited reads, a direct
action and a workflow run, deactivation revoking the token at once, the audit chain verifying,
and the login rate limit answering 429 with `Retry-After`). Then the Playwright browser tests run
against the same stack (screenshots uploaded): the 11 dashboard flows and, since Phase 11, **the
first sale on this fresh install** (`first-sale.spec.ts`: CSV imports, a rep takes a lead to an
accepted quote, finance invoices and records the payment, the worker marks the invoice paid; since
Phase 12 also the first refund, paid in manual mode with a UTR, and two email checks). **Email in
CI:** a Mailpit container (a mail catcher with an HTTP API) joins the stack's outbound network as
`mailpit`, the SMTP settings are appended to `deploy/.env`, and the browser test reads the mailbox:
the finance analyst must receive "Refund to pay: RF-…", and the rep resets a forgotten password
from the emailed link and signs in with the new one. **Since Phase 13** the smoke test makes the
admin set up MFA through the API (gated first, then a computed TOTP code, then sign-in with a
ticket and the next code) and hands the secret to the browser tests, where the admin signs in
with a code and a new finance manager sets MFA up in the browser; an rclone S3 server stands in
for the storage provider, the new backup must be copied off-site and stored as ciphertext, and
the restore drill restores from the off-site copy. Before the restore drill, the backup's own
heartbeat row must exist with its free-space figure. Then
the edge-error check: the API container is stopped and `/api` must answer a typed 503 with
`Retry-After` while the dashboard still loads; after it restarts, a 1.1 MB body must get `413`. Then the restore drill: back up, verify the dump in
a scratch database, create a user *after* the backup, restore, and check that the smoke's ticket is
there, the later user is gone and the audit chain still verifies; then sign in again. Finally the
installer is re-run and must leave `deploy/.env` unchanged. The first push passed all of it.

**Still not done (and why).** A real server and domain (needs the owner's infrastructure; one
command, plus an SMTP account and two free healthchecks.io checks). High availability (one
server by decision: a server failure means a restore, losing at most a day unless dumps are taken
more often or WAL archiving is added). Single sign-on (accounts are admin-managed with MFA for
approvers since Phase 13; people reset their own password by email since Phase 12). Off-server
backup copies are built in since Phase 13 but need the owner's bucket and passphrase. Metrics dashboards and log search (alerts cover the
conditions in §13.13; anything else is in the JSON logs). Images are scanned by Trivy in CI, but
their digests are not pinned. Payouts are recorded by hand, not sent through a bank API (§11.8).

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

1. *How would you deploy this to production?* It ships with a one-server production stack
   (`deploy/`): Caddy for HTTPS and headers, the API and worker from one image with read-only
   filesystems, PostgreSQL on an internal network, a one-shot migrate job with owner credentials
   while the app uses the restricted role, nightly dumps and a scripted restore. CI installs it
   with the same script an operator uses and drills the restore on every change. For more scale
   or availability: managed PostgreSQL with point-in-time recovery and several API servers behind
   a load balancer (the rate-limit counters are already in PostgreSQL, so they are shared).
2. *Why do migrations use different credentials than the app?* Least privilege. The app cannot
   alter or drop schema objects, delete rows or edit the audit log, so a compromised app process
   is limited to what the business logic could do anyway.
3. *How do you keep local and CI environments consistent without Docker locally?* Pin the native
   toolchain (`environment.yml`), lock Python and npm dependencies, share the database init script
   between compose and CI, run the same checks in both, and verify the Docker path in CI because it
   cannot run locally.
4. *What is the difference between backups and an audit log?* An audit log records what happened.
   A backup lets you restore state after loss or corruption. You need both. Here the backup service
   dumps nightly and CI proves a dump restores (and that data written after it disappears), while
   the audit chain still verifies after the restore.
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

