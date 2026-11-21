# 16. Technology Selection and Engineering Trade-offs

> **Chapter status.** Written for every technology chosen and in use (**Implemented**, versions
> taken from `uv.lock`, `package-lock.json` and the running tools). React, TypeScript and Vite are
> in use since Phase 8 (Chapter 15); Docker, docker compose and GitHub Actions since Phase 9
> (Chapter 17; Docker runs in CI only, not on the development machine).
> LangGraph is in use since Phase 5. No performance claims below come from benchmarks of this
> project. None have been run; performance notes describe well-known characteristics.

## 16.1 Versions in use (Phase 2)

| Component | Version | Source |
|---|---|---|
| Python | 3.12.16 | micromamba environment |
| PostgreSQL | 16.15 | micromamba (conda-forge) |
| pgvector extension | 0.7.4 | `pg_extension` |
| pg_trgm extension | 1.6 | `pg_extension` |
| FastAPI | 0.162.5 | `uv.lock` |
| uvicorn | 0.54.0 | `uv.lock` |
| Pydantic / pydantic-settings | 2.14.3 / 2.16.2 | `uv.lock` |
| SQLAlchemy | 2.0.57 | `uv.lock` |
| Alembic | 1.20.1 | `uv.lock` |
| psycopg (3) | 3.3.9 | `uv.lock` |
| pgvector (Python) | 0.5.1 | `uv.lock` |
| PyJWT | 2.15.1 | `uv.lock` |
| structlog | 26.1.0 | `uv.lock` |
| pytest / ruff / mypy | 9.2.0 / 0.17.4 / 2.4.1 | `uv.lock` |
| uv | 0.13.7 | toolchain |
| pandoc (handbook build) | 3.14 | toolchain |

`pyproject.toml` states minimum versions with a comment explaining each dependency. `uv.lock`
pins exact versions, so every install is reproducible. Dependencies are added only in the phase
that first uses them.

## 16.2 Each choice: why, alternatives, costs

### Python 3.12
- **Why:** the language of the LLM and data ecosystem; mature typing (`StrEnum`, `X | Y` unions,
  `typing.Protocol`); the owner's learning goal.
- **Alternatives:** TypeScript/Node (one language with the frontend), Go (performance, static
  binaries), Java/Kotlin (enterprise ecosystems).
- **Costs:** slower than compiled languages; the GIL limits CPU parallelism in one process. Neither
  matters here: the workload is I/O-bound (database, LLM calls).
- **Mitigation for dynamic typing:** `mypy --strict` over the whole application package, and ruff.

### FastAPI (+ uvicorn)
- **Why:** type-hint-driven validation through Pydantic, built-in dependency injection (used for
  sessions, users, clock, permissions), automatic OpenAPI (the planned frontend types are generated
  from it), and support for both sync and async routes.
- **Alternatives:** Django + DRF (batteries included: ORM, admin, auth, but heavier, with its own
  ORM in place of SQLAlchemy); Flask (minimal, validation and DI by hand); Litestar (similar to
  FastAPI).
- **Costs:** less built in than Django (no admin, no auth system); dependency injection can hide
  control flow from newcomers. Mitigated by keeping `deps.py` small and documented.
- **Performance note:** routes are plain `def` running in a thread pool, a deliberate simplicity
  choice with a synchronous database driver. Async would matter for many concurrent slow LLM
  calls, which is a Phase 4–5 consideration.

### Pydantic v2 and pydantic-settings
- **Why:** one validation library for API payloads, configuration, policy parameters, and later
  tool arguments and LLM output. It is a single way to say "this input must have this shape".
- **Alternatives:** dataclasses + manual checks; marshmallow; attrs + cattrs.
- **Costs:** a runtime dependency on a fast-moving library. Mitigated by pinning and by the mypy
  plugin.

### PostgreSQL 16 as the only datastore (ADR-0002)
- **Why:** relational integrity for money (FKs, CHECKs, partial unique indexes, transactions); the
  outbox queue in the same transaction as business writes; pgvector for embeddings; pg_trgm for
  fuzzy duplicate detection; JSONB for schemaless payloads. One system to operate, back up and
  reason about.
- **Alternatives:** MySQL (no partial indexes; weaker CHECK history); SQLite (no concurrency, no
  roles, no extensions; tests on it would test something else); MongoDB (integrity moves into
  application code); a separate vector database (Pinecone, Qdrant) plus Redis plus a broker.
- **Costs:** a single point of failure; vertical scaling first; vector search load would compete
  with transactions at large scale (thresholds in Chapter 2 §2.13).

### SQLAlchemy 2.0 (ORM + Core) and psycopg 3
- **Why:** typed `Mapped[...]` models checked by mypy; full access to PostgreSQL features (partial
  indexes, `FOR UPDATE SKIP LOCKED`, server defaults, computed columns); the unit-of-work session;
  `version_id_col` optimistic locking; Alembic integration.
- **Alternatives:** raw SQL with psycopg (maximum control, much more boilerplate); SQLModel (thin
  layer over SQLAlchemy + Pydantic; fewer escape hatches); Django ORM (tied to Django); Tortoise
  (async).
- **Costs:** a large API with subtle session semantics (flush timing, expiry, identity map).
  Mitigated by explicit choices (`autoflush=False`, `expire_on_commit=False`, no lazy-loading
  relationships yet) documented in Chapter 3 §3.8.

### Alembic
- **Why:** the standard migration tool for SQLAlchemy; autogenerate as a starting point; plain
  Python for the many things autogenerate cannot express.
- **Alternatives:** raw SQL migration files (Flyway, sqitch); Django migrations.
- **Costs:** autogenerate's blind spots (cycles, extensions, grants, triggers), which caused two
  real bugs that review caught. Mitigated by the round-trip and drift tests.

### PyJWT for development tokens
- **Why:** small, well-known, explicit about algorithms. Signs the access tokens for both password
  sign-in and the development sign-in.
- **Alternatives:** session cookies; an identity provider (Keycloak, Auth0, Cognito) with OIDC.
- **Costs:** no refresh tokens (an 8-hour token, then sign in again) and no SSO. Revocation needs
  no blacklist: each token carries the user's `token_version`, compared with the row the request
  loads anyway (§14.9). Passwords use the standard library's scrypt, so no extra dependency.

### structlog
- **Why:** JSON logs from a processor pipeline, so redaction is one processor every log line passes
  through; context variables for run/trace ids.
- **Alternatives:** stdlib `logging` with a JSON formatter; loguru.
- **Costs:** one more dependency; uvicorn's own logs still bypass it (Phase 7).

### pytest against real PostgreSQL; ruff; mypy --strict
- **Why:** the database's constraints and privileges are behaviour under test. Savepoint isolation
  keeps the suite fast. ruff gives linting and import sorting, including the `DTZ` rules against
  naive datetimes. Strict mypy catches type errors across the codebase.
- **Alternative:** SQLite or mocked sessions, which are faster to set up but test none of the
  constraints, triggers or grants.
- **Costs:** tests need a running PostgreSQL (`make db-up`). CI runs a `pgvector/pgvector:pg16`
  service container (Phase 9).

### micromamba + uv (ADR-0012)
- **Why:** the machine has no Docker, no root and an old system Python. micromamba installs
  Python 3.12 and PostgreSQL 16 + pgvector in user space from conda-forge. uv resolves and locks
  Python dependencies quickly and reproducibly.
- **Alternatives:** Docker (unavailable here); system packages (no root); pyenv + building
  PostgreSQL from source; the `pgserver` wheel (bundles PostgreSQL, but its last release was in
  2024).
- **Costs:** local packaging differs from the Docker/CI packaging. Mitigated by pinning the
  toolchain (`environment.yml`: Python 3.12.16, PostgreSQL 16.15, pgvector 0.7.4, uv 0.13.7),
  sharing the database init script, and running the full suite in both environments.

### pandoc + headless Chromium for this handbook
- **Why:** one Markdown source → GitHub-readable Markdown, DOCX (pandoc) and PDF (pandoc HTML
  printed by Chromium). Chromium renders SVG diagrams, the ₹ sign and MathML formulas without a
  multi-gigabyte TeX installation. Mermaid diagrams are rendered by a pinned local `mermaid.min.js`
  inside the same browser.
- **Alternatives:** LaTeX (best typography, very large install); WeasyPrint; Word as the source.
- **Costs:** page-layout control is weaker than LaTeX, and diagram labels need PNG rasterization
  for Word.

## 16.2b Phase 4 choices, now in use

| Choice | Alternatives | Why | Evidence |
|---|---|---|---|
| Own LLM client (`app/llm/`, ~780 lines), no LangChain in the app (ADR-0004) | LangChain, provider SDKs everywhere, LiteLLM | One retry/repair/validation policy for every provider, per-attempt cost rows, fault injection, typed failures | LangChain's default structured output failed 12/12 on the local model; its `json_mode` accepted an invented invoice number; retrieval identical (§8.5–8.8) |
| OpenAI-compatible adapter on `urllib` | `openai` SDK, `httpx` | One POST does not justify a dependency; error mapping visible | `test_llm.py` adapter tests against a local fake server |
| Ollama 0.32.15 (conda-forge) + `qwen2.5:3b` Q4_K_M | llama.cpp server, vLLM, LM Studio; larger models | Fits a 4 GB RTX 3050; OpenAI-compatible API; installs without root | 0.7–1.8 s per call warm, ~5.4 s cold (§6.10). Note the Qwen Research licence of the 3B size (§5.1) |
| Anthropic adapter, official SDK, optional extra | none | Paid comparison path of D3; not required to run anything | `test_llm_anthropic.py` with the real SDK against a fake server |
| `all-minilm` (384-d) embeddings via Ollama | sentence-transformers + PyTorch, larger embedders | 46 MB, no PyTorch, matches `vector(384)` | vector Recall@5 0.867, MRR 0.789 (§7.10) |
| pgvector exact search, no ANN index; hybrid RRF k = 60 | dedicated vector DB, HNSW now | 38 searchable chunks; same database and transaction as business data | §7.5, §7.10 |
| Experiments as a separate uv project (`experiments/pyproject.toml`) | dev dependencies in the app | The app can never import LangChain by accident; versions pinned with `exclude-newer` | `make exp-sync` |
| LangGraph 1.2.22 + `langgraph-checkpoint-postgres` 3.2.1 (Phase 5, ADR-0003) | hand-written state machine (as Config A), Temporal-style workflow engine | Explicit conditional edges, reducers, durable `interrupt()` with a PostgreSQL checkpointer in the same database; no business logic inside it | `test_config_c.py` (every edge, restart, failure matrix); Chapter 9 |

## 16.3 Added in Phases 8 and 9 (Implemented)

| Technology | Version | Why (short) | Phase |
|---|---|---|---|
| React + TypeScript + Vite + TanStack Query + React Router | 19 / 5.9 / 8 / 5 / 7 | Typed UI, types generated from OpenAPI, server-state caching (Chapter 15) | 8 |
| openapi-typescript, Vitest, Testing Library | 7.13 / 5 / 16 | Generated API types; component tests in jsdom | 8 |
| Docker (multi-stage images), docker compose, nginx | python:3.12-slim, nginx 1.27 | Reproducible stack on machines that have Docker; verified in CI (Chapter 17) | 9 |
| GitHub Actions | ubuntu-latest | Every check on every pull request, plus the Docker path end to end | 9 |

## 16.4 Decisions that trade capability for simplicity

| Decision | Gave up | Got | Revisit when |
|---|---|---|---|
| Modular monolith | Independent deploy and scaling | Transactions across departments; one deploy | Independent teams or divergent scaling |
| Synchronous runs | Long-running work off the request path | One request = one trace; simple debugging | p95 latency above ~30 s, or worker exhaustion |
| Outbox in PostgreSQL | Broker features (fan-out, replay at scale) | Transactional hand-off, no extra infrastructure | Throughput or external consumers |
| No vector index | Sub-linear search at large scale | Exact results, no tuning | ~10⁶ chunks |
| Sync DB driver, `def` routes | Async concurrency | Simpler code and debugging | Many concurrent slow LLM calls |
| No repository layer | Persistence abstraction | Less pass-through code | Services duplicating query logic |

## 16.5 Interview questions for this chapter

1. *Why FastAPI over Django?* The project needs typed validation, DI and OpenAPI, and
   uses SQLAlchemy for PostgreSQL-specific features. Django's ORM, admin and auth would be unused
   or duplicated. Follow-up: *what do you lose?* Built-in auth and admin. Auth is
   development-only here and documented as a limitation.
2. *Why not a dedicated vector database?* A few hundred chunks need no approximate index. Keeping
   embeddings in PostgreSQL avoids a second consistency boundary, and the thresholds for moving are
   written down.
3. *Why SQLAlchemy and not raw SQL?* Typed models checked by mypy, unit of work, optimistic locking
   and Alembic integration, while still allowing raw SQL where needed (the migration uses it for
   views, triggers and grants).
4. *Why micromamba instead of Docker?* The development machine has no Docker or root. The
   decision is recorded with its downside (packaging differs from CI) and its mitigation (same
   PostgreSQL major version, same tests in both).
5. *What trade-off would you most like to revisit?* Synchronous `def` routes with a sync driver.
   That is fine for the API skeleton, but LLM-bound runs may justify async or a job queue. The
   benchmark's latency numbers will decide, not taste.
