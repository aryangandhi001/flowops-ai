# 2. Complete System Architecture

> **Chapter status.** Designed in Phase 1 (`01`, `03`, `05`; ADR-0001 to ADR-0014) and
> **implemented and tested in Phases 2–9**: every module in §2.3 exists, the worker and gateway
> run, the dashboard reads the API, and the Docker topology (§2.12) is verified in CI. Reviewed in
> Phase 10 (2026-11-21). What is still not built is named where it matters (retrieved policy text
> is not yet put into prompts, §2.7). The production stack (`deploy/`, Chapter 17 §17.7) is
> verified in CI but not yet installed on a real server.

## 2.1 The architecture in one picture

![Figure 2.1](diagram:01-architecture-01)

*Figure 2.1 — System context (design). Humans use a React dashboard, which calls one FastAPI
backend. The same codebase runs as a second process, the worker, for background work. Both talk
to one PostgreSQL database. The LLM provider is optional (dashed edge). The payout gateway is
simulated and has its own transaction boundary. **All of it exists** since Phase 9; the LLM is
optional, and the benchmark ran it locally (`qwen2.5:3b`).*

What runs today, with the modules each process loads:

```mermaid
flowchart TB
  U["Dashboard (React, Phase 8) or HTTP client"] --> API
  subgraph API["API process: FastAPI + uvicorn"]
    R["routes: runs, approvals, direct actions, reads, audit, metrics"]
    W["workflows: Config A rules, Config C LangGraph (B for the benchmark)"]
    X["ToolExecutor: validate, RBAC, policy, approval, idempotency, audit, verify"]
    SV["services: sales, support, finance (transition tables, row locks)"]
    R --> W --> X --> SV
  end
  subgraph WK["Worker process (same code)"]
    OB["outbox dispatcher: order.created, payment.recorded"]
    RC["stuck-payout reconciler"]
  end
  LLM["LLM provider (optional; local Ollama in the benchmark)"]
  GW["Simulated payout gateway (own transaction)"]
  PG[("PostgreSQL 16 + pgvector: 29 tables, CHECKs, audit hash chain, outbox, checkpoints")]
  W -. "understand, choose, explain (validated)" .-> LLM
  SV --> PG
  X --> GW
  OB --> X
  RC --> X
  WK --> PG
```
*Figure 2.2 — What runs after Phase 9 (**Implemented · Tested**). One codebase runs as the API
and the worker. Every business write passes the ToolExecutor; the LLM only fills validated fields
and picks among options. Migrations and seeding run as the owner role; both processes use the
restricted application role.*

## 2.2 Architectural style: a modular monolith

FlowOps is **one codebase, one deployable image, one database schema**, divided into modules
with enforced import rules (ADR-0001). It is not a set of microservices.

**Why.** The three departments share entities and invariants: one invoice per order, refunds
bounded by what was paid. In one database these are foreign keys, CHECK constraints and
single transactions. Across microservices each would become a distributed protocol (sagas, event
contracts, eventual consistency) with failure modes of its own. The project has one developer,
one deployment target and no independent scaling needs. Microservices would add network
failures, deployment orchestration and data duplication, and solve no problem the project has.

**What "modular" means concretely.** Modules talk through Python function calls with typed
inputs, not HTTP. Three dependency rules keep the boundaries meaningful (`01` §3). They are
checked by import-linter contracts in `make lint` and CI (**Implemented**, Phase 7; seven
contracts, see Chapter 13 §13.11):

1. `services`, `policies`, `approvals` never import `llm`, `agents` or `workflows`. Business
   logic must be correct and testable with no model present.
2. `llm` and `agents` never import `database` or `models`. The model has no path to the database.
3. The only way from `workflows` or `api` into a business write is `tools.ToolExecutor`
   (ADR-0006). This makes "every business write is audited" a structural property instead of a
   promise.

**Trade-offs accepted.** One process failure takes down every department. Modules cannot be
scaled or deployed independently. A bad migration affects everything. Discipline at module
boundaries depends on tooling (the planned import-linter) rather than on network separation.
§2.12 lists the conditions under which the decision would be revisited.

## 2.3 Component interaction

![Figure 2.3](diagram:01-architecture-02)

*Figure 2.3 — Module dependency graph (design). Arrows point from caller to callee. `core`
(configuration, errors, clock, money) and `observability` are used by everything and omitted.*

| Module | Responsibility | Must never | Status |
|---|---|---|---|
| `api` | Parse and validate HTTP input, authenticate, map domain errors to RFC 9457 responses | Contain business rules; write business tables except via `tools` | **Implemented · Tested** (runs, approvals, direct actions, reads, audit, metrics; Phases 2–8) |
| `core` | Settings, error hierarchy, money, clock, security (roles, permissions, JWT), text normalization | Import from higher layers | **Implemented · Tested** |
| `database` + `models` | Engine and session factories, declarative base, 29 ORM models | Contain business logic beyond constraints | **Implemented · Tested** |
| `observability` | JSON logs with redaction; later traces, token and cost capture | Log secrets or unredacted PII | **Implemented · Tested** (JSON logs, redaction, `request_id`/`run_id`, access log; Phase 7) |
| `policies` | Catalog of policy keys and parameter schemas; later the evaluation engine | Call the LLM; have side effects | **Implemented · Tested** (catalog, validation, the policy engine; Phase 3) |
| `seed` | Idempotent loading of policies and the base world | Modify existing rows | **Implemented · Tested** |
| `services` | Domain operations, transition tables, row locking | Open their own transactions; call the LLM | **Implemented · Tested** (Phase 3) |
| `tools` | Registry and `ToolExecutor`, the single write path | Execute an unregistered tool; skip a guard stage | **Implemented · Tested** (Phase 3; 24 tools) |
| `approvals` | Approval lifecycle and guard | Accept a decision from a non-human or from the requester | **Implemented · Tested** (Phase 3) |
| `audit` | Append rows in the caller's transaction; hash chain; verification | Update or delete | **Implemented · Tested** (Phase 3; hash chain) |
| `llm` | Provider-independent client: timeouts, retries, validation, usage | Know business entities | **Implemented · Tested** (Phase 4) |
| `agents` | Narrow LLM tasks with typed contracts | Touch the database; be the final authority | **Implemented · Tested** (Phase 4) |
| `retrieval` | Policy-document ingestion and hybrid search | Decide anything | **Implemented · Tested** (Phase 4; not yet used by any workflow) |
| `workflows` | Run lifecycle; Config A driver, Config B loop, Config C graph | Write business tables directly | **Implemented · Tested** (Phase 3 Config A, Phase 5 Configs B and C) |
| `evaluation` | FlowOps-Bench runner, graders, metrics | Use an LLM judge for pass/fail | **Implemented · Tested** (Phase 6) |

## 2.4 Backend architecture (layers)

From the outside in, a request passes through these layers (all implemented):

1. **ASGI server** (uvicorn) receives HTTP and calls the FastAPI application.
2. **Routing and validation** (FastAPI + Pydantic): path, query and body are parsed into typed
   schemas. Invalid input becomes a `400 VALIDATION_ERROR` problem response before any of our
   code runs.
3. **Dependencies** (`backend/app/api/deps.py`): settings, the clock, one database session and
   transaction per request, the authenticated user, and permission checks are *injected* into the
   route function.
4. **Error mapping** (`backend/app/api/errors.py`): domain exceptions carry a stable code and an
   HTTP status, and are turned into `application/problem+json`. Unexpected exceptions are logged
   and returned without internals.
5. **Workflows**: create a run, drive it through its steps, persist each step.
6. **ToolExecutor**: the only path to a business write.
7. **Services**: domain logic inside the executor's transaction.
8. **Database**: constraints, triggers and privileges as the last line of defence
   (implemented).

Chapter 3 explains layers 1–4 at code level.

## 2.5 Database architecture

One PostgreSQL 16 database holds everything: business data, workflow runs and their traces,
the audit log, the outbox queue, policy documents and their vector embeddings (pgvector). There
is no Redis, no message broker and no separate vector database (ADR-0002). The reasons:

- Relational integrity for money needs a relational database.
- The outbox queue must commit *in the same transaction* as the business change. A separate
  broker cannot share that transaction.
- At this scale (hundreds of policy chunks, thousands of rows) pgvector's exact search is fast
  and needs no separate operational component.

Two database roles divide the privileges (ADR-0014): the **owner** runs migrations and seeding;
the **application role** can only `SELECT`, `INSERT` and `UPDATE`, has no `DELETE` on any table,
and only `INSERT`/`SELECT` on `audit_logs`. Chapter 4 covers the schema in full.

## 2.6 Frontend architecture (Implemented · Tested, Phase 8)

A React + TypeScript single-page app (Vite build), with TanStack Query for server state and
React Router for navigation. Its TypeScript API types are generated from the backend's
OpenAPI schema (`make frontend-types`), and a test fails if they are stale, so the frontend
cannot drift from the API contract. Ten views are specified:
overview, task input, sales, support, finance, run timeline, approval queue, audit viewer with
chain verification, benchmark dashboard, and errors/escalations (`08` Phase 8). The frontend
holds no business logic and no secrets. It renders model-generated text as text, never as HTML.
Chapter 15 documents the implementation.

## 2.7 LLM integration architecture (Implemented · Tested, Phase 4)

The LLM sits **behind two layers of indirection** and on the **untrusted** side of the trust
boundary (`05` §1):

- `llm/` is a provider-independent client (ADR-0004): one interface with adapters for an
  OpenAI-compatible endpoint (which also covers local servers such as Ollama), the Anthropic SDK,
  a *scripted* adapter that replays fixed outputs for deterministic tests, and a fault-injecting
  wrapper. It owns timeouts, retries with backoff, structured-output validation and token and
  cost accounting. It knows nothing about invoices or refunds.
- `agents/` defines *what we ask*: four narrow tasks (`understand`, `disambiguate`,
  `select_option`, `explain`). Each has a versioned prompt and a Pydantic output schema with
  closed enums and bounded strings.

What the model may return is only JSON that validates against those schemas. It can never set
prices, pick a record that is not in the candidate list, call a tool outside the candidate set,
approve anything, see SQL or change policy (`01` §5.1). Invalid output gets one repair attempt,
then a deterministic fallback, then escalation. The project uses open-weight models by default
(decision D3: a small quantized model locally via Ollama, a stronger open model for benchmark
runs on a cloud GPU notebook). A paid API is optional, for comparison only.

Two tables for this already exist and are tested at the constraint level: `llm_calls` (per-call
tokens, latency, cost, status; raw prompts are deliberately not stored) and
`policy_chunks` (text, a generated full-text vector, a 384-dimension embedding column).

## 2.8 Orchestration architecture (Implemented · Tested, Phase 5)

Config C is a LangGraph `StateGraph` (ADR-0003):

![Figure 2.4](diagram:03-state-machines-02)

*Figure 2.4 — Config C orchestration graph (design, `03` §2). Each node has one job. The LLM
appears only in `understand`, in a constrained choice inside `plan`, and in the explanation in
`finalize`. `check_policy`, `gate_approval`, `execute` and `verify` are deterministic.*

| Node | Who | Why |
|---|---|---|
| `validate_input` | Deterministic | Length limits, actor checks, idempotency lookup, marking untrusted segments |
| `understand` | LLM (one structured call) + validators + rule-parser fallback | Free text varies without bound; rules break on paraphrase and negation |
| `resolve_context` | Deterministic reads + retrieval ranking | Records are found by keys; if several remain, the LLM may only pick from the listed candidates |
| `plan` | Deterministic eligibility; LLM chooses only when ≥2 options are eligible and the choice depends on language | Eligibility is a rule; preference is language |
| `check_policy` | Deterministic | Authorization and limits must never depend on a sampled token |
| `gate_approval` | Deterministic + human | The graph pauses with `interrupt()`; the authority is the approval row in the database |
| `execute` | `ToolExecutor` | The single guarded write path |
| `verify` | Deterministic read-back | A successful tool return is not proof |
| `finalize` | Template + optional LLM explanation, fact-checked | Every amount and ID in the explanation must appear in the outcome |

**The checkpoint is not the source of truth** (ADR-0003). LangGraph persists graph state so a
paused run can resume after a restart. Authority, however, lives in the business tables. On
resume, the executor re-reads the approval row and re-runs every guard. A forged resume payload
(`{"approved": true}`) therefore achieves nothing (bypass test #9 in `05` §3.1).

## 2.9 External integrations and cross-department data flow

FlowOps has exactly two external dependencies, both deliberately narrow:

| Integration | Real or simulated | Boundary | Status |
|---|---|---|---|
| LLM provider | Real (local Ollama or a cloud endpoint), optional | HTTPS/HTTP call with timeout; output is untrusted | **Implemented · Tested** (Phase 4; OpenAI-compatible and Anthropic adapters) |
| Payout gateway | Simulated: table `sim_gateway_payouts` | Separate connection and transaction, idempotency key `payout:{refund_number}`, no foreign keys to our tables | **Implemented · Tested** (Phase 3; crash points Phase 7) |

The gateway is simulated *as if* it were external because the hard problem is real: a payment
provider cannot join our database transaction. If we commit before calling it, a crash leaves
the refund marked done with no payout. If we call it first, a crash leaves a payout that our
database does not know about. The design (`01` §8.3) splits the work into three steps: commit
`processing`; call the gateway with an idempotency key; commit `processed`. A stuck refund is
completed by re-calling the gateway with the *same* key, which returns the original payout
instead of paying twice.

**Data flow between departments: the transactional outbox** (ADR-0008, Implemented · Tested, Phase 3). When a write
implies work for another department, the executor inserts a `domain_events` row in the
same transaction. A worker claims pending rows with `SELECT … FOR UPDATE SKIP LOCKED` and runs
the handler as the `system` principal through the same executor. Failed attempts are retried
with backoff. After five attempts the event goes to `dead` and an escalation is opened.

```mermaid
sequenceDiagram
  autonumber
  participant Ex as ToolExecutor (accept_quote)
  participant DB as PostgreSQL
  participant W as Worker
  participant Fin as ToolExecutor (generate_invoice, system principal)
  Ex->>DB: BEGIN
  Ex->>DB: quote accepted, order inserted
  Ex->>DB: domain_events row order.created (pending)
  Ex->>DB: tool_execution + audit rows
  Ex->>DB: COMMIT (all or nothing)
  W->>DB: claim pending events FOR UPDATE SKIP LOCKED
  W->>Fin: handle order.created
  Fin->>DB: BEGIN, insert invoice (unique order_id), audit, COMMIT
  W->>DB: event processed
  Note over W,DB: on failure: attempts + 1, retry later with backoff, after 5 attempts dead + escalation
```

*Figure 2.5 — Cross-department hand-off through the outbox (design). The order and the event
commit together, so an order can never exist without its "invoice me" signal. The invoice's
unique `order_id` makes a redelivered event harmless.*

Why not call Finance directly from Sales? If invoice generation failed, either a valid order
would be rolled back or it would be left uninvoiced with no record of the problem. Why not a
message broker? The outbox *is* the queue at this scale, it is transactional with the data,
and it needs no extra infrastructure.

## 2.10 Request lifecycle

![Figure 2.6](diagram:01-architecture-03)

*Figure 2.6 — Lifecycle of a support refund above the auto-approval limit (design, Config C).
The resumed graph re-runs the full executor guard; the resume call is only a wake-up signal.*

Runs execute **synchronously** inside the API request until they reach a terminal state or an
approval interrupt (ADR-0008). This is bounded: at most 6 LLM calls and 25 graph steps in Config C,
10 turns and 8 writes in Config B, and a timeout on every LLM call. It keeps one request equal to
one trace, which makes debugging and teaching easier. The run row is written at the first step, so a
client that loses the connection can still fetch the run. Switching to a queue becomes justified
when p95 latency or concurrency makes holding HTTP connections impractical.

The lifecycle that exists today is much shorter: request → uvicorn → FastAPI routing → Pydantic
validation → dependencies (session opened, transaction begun, token decoded, user loaded from
the database) → route function → response or problem+json → transaction committed or rolled back.
Chapter 3 §3.4 walks through it with code.

## 2.11 The ToolExecutor: the single write path (Implemented · Tested, Phase 3)

![Figure 2.7](diagram:01-architecture-04)

*Figure 2.7 — ToolExecutor stages, as implemented in `tools/executor.py`. Each stage can stop the call with a typed reason, and
every stopped call is recorded as well.*

The order of the stages matters. A tool must be registered and allowed before its arguments are
even parsed. Arguments must validate before permissions are checked against them. Right after
permission comes the **idempotent-replay** check: an operation that already succeeded returns its
stored result and is not re-evaluated (re-checking it would find its approval already `executed`
and wrongly block it). Then policy, then the approval gate, then the transaction. Inside the
transaction, **postconditions** are read back *before* commit: a tool that "succeeded" but left
the wrong state is rolled back and reported as `verification_failed` and escalated, never as
success. (The Phase 1 design placed replay after the approval gate and verification after commit;
Phase 3 changed both, see `01` §Figure 1.4 note and Q41, Q47.)

Three configurations drive the same executor, which turns the benchmark into an *ablation*:

| | A — Deterministic | B — Basic LLM tool calling | C — FlowOps AI |
|---|---|---|---|
| Understanding | Rule parser | LLM reads request + policy text | LLM structured extraction, validated; rule-parser fallback |
| Deciding | Fixed playbooks | LLM chooses any tool in any order | Playbook computes eligible actions; LLM chooses among them |
| Tool arguments | From resolved records | Generated by the LLM | From resolved records; LLM supplies only bounded fields |
| AuthN, RBAC, DB constraints | Yes | **Yes** | Yes |
| Policy engine + approval gate | Yes | No (policies only as prompt text) | Yes |
| Idempotency + verification | Yes | No | Yes |

Config B keeps ordinary application security on purpose. Otherwise a win for C would only
show that "having authentication beats not having it" (`01` §4, fairness note).

## 2.12 Deployment architecture

```mermaid
flowchart TB
  subgraph Now["Implemented: local development (one Linux machine, no Docker, no root)"]
    direction LR
    subgraph Store["D: drive, /mnt/d/flowops-ai-store"]
      MM["micromamba env: Python 3.12, PostgreSQL 16, pgvector"]
      VENV["uv virtualenv + caches"]
    end
    subgraph Repo["~/flowops-ai (ext4)"]
      CODE["backend/, config/, benchmark/, scripts/"]
      PGD[".pgdata: PostgreSQL data directory"]
      ENV[".env (git-ignored, mode 600)"]
    end
    UV["uvicorn :8000, make run-api"]
    PG["postgres :5433, scripts/db.sh"]
    UV --> PG
    PG --- PGD
  end
  Now ~~~ Later
  subgraph Later["Docker Compose (Phase 9; verified in CI)"]
    direction LR
    FE["frontend: nginx + static build :8080"]
    MG["migrate (one-shot): alembic, checkpoints, seed"]
    APIc["api container"]
    WKc["worker container (same image)"]
    PGc[("postgres + pgvector container, volume")]
    FE --> APIc
    APIc --> PGc
    WKc --> PGc
    MG --> PGc
  end
```

*Figure 2.8 — Deployment architecture. Top: the local setup (**Implemented**, reproduced from a
clean clone). Bottom: the Docker Compose topology (**Implemented**, Phase 9; verified end to end in
CI, not runnable on the development machine, which has no Docker). The production variant
(`deploy/compose.yaml`: Caddy in front, internal-only database network, backups) is in Chapter 17
§17.7, also verified in CI.*

The local environment is unusual and documented in ADR-0012 and Chapter 17: no Docker, no root,
system Python 3.10, and a nearly full `/home`. The toolchain therefore lives on a Windows NTFS
drive mounted at `/mnt/d`, while the PostgreSQL data directory stays on ext4, because PostgreSQL
refuses to start in a directory without `0700` permissions, which NTFS cannot provide.

## 2.13 When this architecture should change

| Current choice | Reconsider when |
|---|---|
| Modular monolith | Independent teams need independent deploy cadence, or one module's scaling profile diverges sharply (e.g. LLM-bound orchestration) |
| Synchronous runs | p95 run latency above ~30 s, or concurrent runs exhaust API workers |
| Outbox in PostgreSQL | Event throughput or fan-out to external consumers outgrows polling |
| pgvector in the same database | Corpus above ~10⁶ chunks, or retrieval load competes with transactional load |
| One global audit hash chain | Audit inserts become a contention bottleneck → per-entity or per-partition chains |
| Inline LLM calls | Rate limits or cost push toward batching, caching or a gateway |

## 2.14 Common mistakes this architecture avoids, and how to debug it

- **Business logic in route handlers.** It makes rules untestable without HTTP and impossible to
  reuse from the worker. FlowOps keeps routes thin; domain errors are raised in `core.errors` and
  mapped in one place.
- **Letting the model hold credentials.** A model with a database connection or broad API key is
  a confused deputy. In FlowOps the model is not a principal; actions run with the invoking human's
  permissions.
- **Treating the orchestration checkpoint as truth.** A checkpoint can be stale or forged. The
  executor always re-reads the database.
- **Cross-service calls for in-process work.** Every network hop is a new failure mode. Modules
  call functions.

**Debugging today.** `GET /readyz` distinguishes "process up" from "database reachable and at
the expected migration revision". A `503 DEPENDENCY_UNAVAILABLE` response includes
`current_revision` and `expected_revision`. Logs are one JSON object per line, so
`jq 'select(.event=="unhandled_exception")'` finds failures. `scripts/db.sh status` and
`$PGDATA/server.log` show the database side.

## 2.15 Interview questions for this chapter

1. *Why a modular monolith and not microservices?* Shared invariants across departments are
   cheap inside one database transaction and expensive across services. One developer, one
   deployment and no divergent scaling needs. The modules still have enforced import rules, so a
   later split would follow existing seams. Follow-up: *what would make you split?* Independent
   teams, or a module (e.g. orchestration) whose scaling and failure profile differs sharply.
2. *Why is the outbox written in the same transaction as the order?* So the order and the signal
   to invoice it are atomic. Without that, a crash between them leaves an order nobody invoices.
   Follow-up: *what about duplicate delivery?* The worker may deliver twice, and the handler is
   idempotent because `invoices.order_id` is unique.
3. *Why does the LangGraph checkpoint not hold authority?* Checkpoints are serialized state that a
   client can resume with arbitrary input. The approval decision is a row written by an
   authenticated human endpoint, and the executor re-reads it and recomputes the payload hash on
   every attempt.
4. *How does Config B differ from C, and why keep auth in B?* B lets the LLM pick any tool with
   generated arguments and has no policy engine, approval gate, idempotency or verification. It
   keeps authentication, RBAC, validation and constraints, so the comparison isolates the control
   layer rather than basic security.
5. *Why simulate the payment gateway with its own transaction?* To model the real problem of an
   external side effect that cannot be rolled back with your database. The three-step pattern
   plus idempotency keys is the standard answer, and the simulation lets it be fault-tested.
6. *What exists today versus the diagram?* All of Figure 2.1 runs (Figure 2.2), but there is no
   production deployment, retrieved policy text is not yet in prompts, and the auth is
   development-only. Saying this precisely, without overclaiming, is the point of the question.
