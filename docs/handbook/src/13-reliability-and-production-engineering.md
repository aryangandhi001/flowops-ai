# 13. Reliability and Production Engineering

> **Chapter status.** Written through Phase 7 (2026-11-21). The database and API mechanisms
> (Phase 2), the executor, retries, outbox, worker and reconciler (Phase 3) and the Phase 7
> hardening (failure matrix, payout crash points, guard sweep, log correlation,
> `/metrics/summary`, module-boundary contracts, latency profile) are **Implemented · Tested**.
> §13.9 traces every failure in the specification's list with its test; §13.11 explains what
> Phase 7 found and fixed. Statuses were re-checked in the Phase 10 review. **Phase 11
> (2026-11-22)** added overload behaviour, measured under load (§13.12, **Implemented · Tested**).

## 13.1 The reliability model in one paragraph

FlowOps assumes that **everything retries and anything can crash between two steps**: browsers
re-submit, clients retry on timeouts, the orchestrator retries failed steps, the outbox redelivers
events, and the process can die at any line. Correctness therefore cannot depend on "this runs
exactly once". It rests on three properties: every unit of work is a **transaction** (all or
nothing), every write is **idempotent** (doing it twice equals doing it once), and every
important state is **persisted and explicit** (a crash leaves a recognizable state, not a
half-done mystery).

## 13.2 Idempotency

**Definition.** An operation is idempotent if applying it more than once has the same effect as
applying it once. `SET status = 'paid'` is idempotent; `amount_paid = amount_paid + 500` is not.

**Why it exists.** Networks cannot distinguish "the request failed" from "the request succeeded but
the response was lost". The only safe client behaviour is to retry, so the server must make
retries harmless.

**How FlowOps does it: three levels** (detail in Chapter 4 §4.8):

| Level | Mechanism | Status |
|---|---|---|
| Request | `Idempotency-Key` header, unique per actor, plus a request hash to detect key reuse with a different body | **Implemented · Tested** (`test_api_actions.py`, `test_failure_matrix.py`) |
| Operation | Deterministic key `sha256(run_id, step, tool, canonical_args)`; unique among *succeeded* executions | **Implemented · Tested** (replay by operation key) |
| Business | Natural unique constraints: one invoice per order, one live refund per ticket, one replacement per ticket, unique bank reference, one open lead per company + product | **Implemented · Tested** |

**Common mistake.** Relying only on request keys. Two *different* requests (two agents handling
the same complaint) carry different keys and would both succeed. Only business-level uniqueness
stops them.

## 13.3 Retries, exponential backoff, jitter, timeouts (Implemented · Tested)

**Definitions.** A *retry* repeats a failed operation. *Exponential backoff* waits
$d_n = d_0 \cdot 2^n$ before attempt $n$, so a struggling dependency gets progressively more
room. *Jitter* randomizes the wait (e.g. uniformly in $[0, d_n]$, "full jitter") so that many
clients that failed together do not retry together, which would recreate the overload
(the *thundering herd*). A *timeout* bounds how long one attempt may take. Without one, a hung
dependency holds resources forever.

**Settings as implemented** (`05` §6, `01` §8): LLM calls time out at 30 s with at most 2 retries
(`FLOWOPS_LLM_TIMEOUT_SECONDS`, `FLOWOPS_LLM_MAX_RETRIES`; `test_llm.py`); database serialization
failures (`40001`) and deadlocks (`40P01`) are retried at most 3 times inside the executor, with
full jitter, and Config C's execute node retries a lost connection 3 times (`test_failure_matrix.py`);
outbox events are retried with backoff and dead-lettered after 5 attempts (`test_outbox.py`). The
design's 120 s wall-clock budget per run was **not built**: runs are bounded instead by Config C's
graph step limit and Config B's 10-turn budget. **Only transient errors are retried.** A policy
denial, a validation error or a unique violation is a *decision*, and retrying it would only
repeat it.

**Already in place:** `pool_pre_ping=True` on every engine, so a database restart costs a
reconnect instead of failing the next query (**Implemented**); `llm_timeout_seconds` and
`llm_max_retries` exist in settings with validated bounds (**Implemented**, unused until Phase 4).

## 13.4 Circuit breakers (relevance assessed)

A circuit breaker stops calling a dependency that keeps failing, fails fast for a cool-down
period, then lets a trial request through. It protects the caller's resources and gives the
dependency time to recover. FlowOps has one external runtime dependency worth considering, the
LLM provider. The design does not plan a full circuit breaker for the MVP: the per-run LLM budget
and timeouts bound the damage, and the deterministic fallback (rule parser, then escalation)
keeps runs moving when the model is unavailable. This will be re-evaluated in Phase 7 against
measured failure behaviour. It is recorded as a gap, not hidden.

## 13.5 Transaction boundaries and partial failure

- **One tool execution = one transaction** (Implemented · Tested, Phase 3): business write + tool-execution record +
  audit row + outbox events commit together. "The write happened but was not recorded" cannot
  occur for internal tools.
- **A workflow run is not atomic.** It spans several transactions. Consistency across them comes
  from persisted run state, idempotent steps and explicit compensation or escalation.
- **External side effects get their own boundary**: the payout gateway is called *between* two
  commits, keyed by `payout:{refund_number}`, so a retry or the reconciler can finish a stuck
  refund without paying twice (Chapter 2 §2.9).

**Implemented today:** one transaction per API request with commit-on-success and
rollback-on-exception (`api/deps.get_session`, `database/session.session_scope`), and the
invariants in Chapter 4 that make a partial or inconsistent write fail at commit.

## 13.6 Compensating actions (partly implemented)

When a later step fails, the system must leave a state that is **consistent and explainable**,
not necessarily "as if nothing happened" (`03` §4):

| Situation | Strategy | Status |
|---|---|---|
| Step N fails transiently | Retry step N with its operation key; earlier steps are already correct | **Tested** (§13.9) |
| Order created, invoicing keeps failing | Order stays; event dead-lettered; escalation `event_dead_lettered` | **Tested** (`test_outbox.py`) |
| Order for a customer on credit hold | Prevented rather than compensated: the policy refuses the order (`order_for_customer`); `cancel_order` exists as an audited compensating tool | **Tested** |
| Replacement created, ticket resolution fails verification | Run `failed` + `verification_failed` escalation; cancelling the replacement is left to the person | Automatic cancel **not built** |
| Gateway paid, our commit lost | **No automatic compensation** (money moved). Refund stays `processing`; retry or the reconciler completes it with the same key | **Tested** (`test_payout_crash_points.py`) |
| Approval rejected after earlier steps | Refund `rejected`; ticket stays open for a person | **Tested** (§13.9) |

A compensation is a new fact (a cancellation), never a deletion. Some effects cannot be undone by
software, and the honest response to those is detection plus human review.

## 13.7 Concurrency and database consistency

Implemented: optimistic `version` columns on mutable entities (`StaleDataError` instead of lost
updates); unique and partial unique indexes for every "only one of these" rule; CHECK constraints
for every money invariant. Also implemented (Phase 3): `SELECT … FOR UPDATE` on money rows with
consistent lock ordering (payment, then invoice); conditional `UPDATE … WHERE status='approved'`
for single-use approvals; `FOR UPDATE SKIP LOCKED` for the outbox; concurrency tests with real
threads against PostgreSQL, with a negative control since Phase 7
(Phase 3 exit criteria). Chapter 4 §4.7 explains each.

## 13.8 Observability

| Signal | Status |
|---|---|
| Structured JSON logs with redaction in the pipeline | **Implemented · Tested** (`observability/logging.py`) |
| Liveness vs readiness (`/healthz` vs `/readyz` with migration-revision check) | **Implemented · Tested** |
| PostgreSQL slow-query log (`log_min_duration_statement = 500` ms) | **Implemented** (`scripts/db.sh init`) |
| `request_id` / `run_id` / `tool` / `event_id` on every log line | **Implemented · Tested** (Phase 7; `observability/http.py`, `RunRecorder`, `ToolExecutor`, dispatcher) |
| One JSON pipeline for structlog *and* the standard library (uvicorn, LangGraph) | **Implemented · Tested** (Phase 7) |
| Structured access log (`http_request`: method, path without query, status, duration) | **Implemented · Tested** (Phase 7; replaces uvicorn's text log) |
| Calls stopped before their handler logged (`tool_blocked`) | **Implemented · Tested** (Phase 7; they were audited but not logged) |
| Execution trace in the database: `workflow_steps`, `tool_executions`, `llm_calls` | **Implemented · Tested** (Phases 3–5) |
| Token and cost accounting per LLM call | **Implemented** (Phase 4) |
| `GET /api/v1/metrics/summary` | **Implemented · Tested** (Phase 7; auditors only) |
| Latency profile per node, tool and LLM purpose | **Implemented** (Phase 7; `flowops-bench latency`) |
| OpenTelemetry export | `STRETCH` |

**Why traces live in PostgreSQL.** The trace is evidence: the dashboard renders it and the
benchmark grades it. Keeping it next to the business data makes it queryable with SQL and lets
one transaction write the business change and its trace together.

**Why liveness and readiness are separate.** An orchestrator restarts a process whose liveness
check fails. If liveness touched the database, a database outage would trigger pointless restart
loops of a healthy process. Readiness answers a different question, whether the process can serve
right now, and it also catches deploying code against an unmigrated database.

## 13.9 Failure scenarios, traced (Phase 7)

Phase 7's exit criterion was a test for each failure in the specification's list, asserting both
the final run status *and* the database state. All of them are in
`backend/tests/test_failure_matrix.py`, run through Config C with a scripted model. Each test
counts the rows of every business table before and after (gateway payouts included, on their own
connection), checks the rows that matter, and runs the global invariants.
`test_every_listed_failure_has_a_test` fails if a listed failure loses its tests.

| Failure | Run ends | Database afterwards |
|---|---|---|
| LLM timeout | rules fallback → `awaiting_approval`; with no rule match → `escalated` (`LLM_UNAVAILABLE`) | ticket + refund request (₹14,160, `pending_approval`) + approval; or only an `llm_unavailable` escalation |
| Invalid output | one repair, then rules → `awaiting_approval` | same as the fallback case; amount computed by code |
| Tool failure | payout rejected → `failed` (`PAYOUT_FAILED`); handler crash → `failed` (`INTERNAL_ERROR`) | refund `failed`, no payout, no credit note; crash rolls back, approval not consumed; `tool_failure` escalation |
| DB connection failure | transient → retried, same result; persistent inside a tool → `failed` (`DEPENDENCY_UNAVAILABLE`) | one refund request, never two; nothing written by the failed call |
| Missing customer | `needs_clarification` | nothing |
| Ambiguous invoice match | `escalated` | payment `needs_review`, no allocation, `ambiguous_match` escalation |
| Duplicate request | same key → same run (HTTP 200, `Idempotent-Replayed`); chaser → `escalated` | no second refund (the chaser opens its own ticket) |
| Policy rejection | `rejected` (`POLICY_DENIED`) | nothing |
| Approval rejection | `rejected` | refund `rejected`, ticket open, no payout |
| Retry exhaustion | execute retries spent on a dead DB → `failed` (`DEPENDENCY_UNAVAILABLE`), typed 503 | the refund request committed before the outage stays, made visible by a `retry_exhausted` escalation |

The design matrix is `01` §8.4.

```mermaid
flowchart TD
  F["Step fails"] --> T{"Transient? timeout, 40001, 40P01, connection lost"}
  T -- yes --> R{"Attempts left?"}
  R -- yes --> B["Back off with jitter; retry with SAME operation key"] --> F2["Step re-executed; idempotency makes a duplicate write impossible"]
  R -- no --> E1["Escalate: retry_exhausted; run ends escalated"]
  T -- no --> D{"Decision error? policy denied, validation, unique violation"}
  D -- yes --> E2["No retry. Run ends rejected or escalated with the reason; audited as blocked"]
  D -- no --> P{"Side effect already happened outside our DB?"}
  P -- yes --> E3["Leave in processing; reconciler re-calls with same key; or escalate verification_failed"]
  P -- no --> E4["Roll back; record failure in a separate transaction; run failed + escalation"]
```

*Figure 13.1 — Failure recovery decision flow (**Implemented · Tested**: §13.9 maps each branch to
a test). A failed step is never reported as a successful business action.*

## 13.10 What Phase 3 implemented: the ToolExecutor as the reliability core

**Status: Implemented · Tested** (`backend/app/tools/executor.py`; Chapter 11 shows it in use).

| Mechanism | Where | Test |
|---|---|---|
| One transaction per tool call: business write + `tool_executions` row + audit row + outbox events | `ToolExecutor._run` (savepoint, then commit) | `test_crashing_handler_leaves_no_partial_writes` |
| Every stopped call recorded (unknown tool, invalid args, unauthorized, policy denied, approval required, failed, verification failed) | `ToolExecutor._blocked` | `test_invalid_arguments_are_rejected_and_audited`, `test_unknown_tool_is_rejected_and_recorded` |
| Operation idempotency: replay of a succeeded operation returns the stored result | operation key = SHA-256 of run, plan step, tool and **exact** arguments | `test_replayed_call_does_not_duplicate` |
| Postconditions read back before commit; failure rolls back and is never success | `ToolSpec.postconditions` | `test_failed_postconditions_roll_back_and_are_not_success` |
| Transient database errors (`40001`, `40P01`) retried ≤ 3 times with full jitter | `_run` retry loop | (no fault-injection test yet: Phase 7) |
| Outbox retries with exponential backoff (30 s × 2ⁿ), dead-letter + escalation after 5 attempts | `outbox/dispatcher.py` | `test_failing_handler_backs_off_then_dead_letters` |
| External side effect between two commits, idempotent by key; stuck-payout reconciler | `gateway/simulated.py`, `outbox/reconciler.py` | `test_lost_gateway_response_is_recovered_without_paying_twice`, `test_stuck_payout_is_completed_without_paying_twice` |
| Pessimistic locks with a fixed order (payment, then invoice) and fresh reads (`populate_existing`) | `services/finance/payments.py`, all `*_by_number(lock=True)` | `test_concurrency.py` (two threads, one invoice) |
| Single-use approvals by conditional UPDATE | `ToolExecutor._consume_approval` | `test_one_approval_cannot_be_executed_twice_concurrently` |
| Compensation as a new fact | `cancel_order` (refused when the invoice is paid) | `test_logistics.py` |
| Worker process | `python -m app.worker` (`make run-worker`), graceful stop on SIGTERM | `test_worker_tick_with_nothing_to_do` |

**Two clocks, one lesson.** Columns written by the database (`now()`) and the application's
injected clock must not be compared with each other. The first Phase 3 test run had 20 failures
from exactly this: outbox events were "not due" because their `available_at` came from the
database (real November) while the system ran on a frozen October clock. The executor now writes
`available_at` from its clock, and the payout reconciler judges staleness entirely in database
time.

## 13.11 What Phase 7 found and fixed

Phase 7 hardens; it does not start testing. Each step below found at least one real defect that
the earlier tests did not catch. That is the useful lesson: tests written to assert the *final
database state* and to inject faults at specific points find different bugs from tests that
assert a status.

1. **Failure matrix** (§13.9). Three gaps: a rejected payout ended the run `failed` with no error
   code (now `PAYOUT_FAILED`); a database that stayed down through the execute node's retries gave
   `INTERNAL_ERROR`, a raw exception and no escalation, although a refund request had been
   committed (now `DEPENDENCY_UNAVAILABLE`, a `retry_exhausted` escalation and a typed error); and
   the API had no 503 for database errors, which `04` requires (now mapped, with no SQL in the body).
2. **Payout crash points** (`test_payout_crash_points.py`). The process is killed after Txn 1,
   after the gateway paid, and after Txn 2. Each case is recovered from the checkpoint and by the
   reconciler, and every path ends with exactly one payout. **Found:** if the reconciler settled
   first, the recovered run's `settle_refund` was refused ("processed → processed"), so a refund
   that was paid correctly was reported as a failed run. Settling is now idempotent by state: an
   already-settled refund is reported, not paid again.
3. **Service-guard sweep** (`test_guard_sweep.py`). Prompted by FIN-036 (Chapter 10 §10.14): call
   every money tool through Config B's reduced executor, with no policy layer. **Found, and serious:**
   a refund above what the customer paid was requested, processed and **paid out by the gateway**,
   and only then did the invoice CHECK refuse the bookkeeping: money out, refund stuck. No benchmark run
   hit it. Fixed at two points: the refund service refuses an amount above the refundable balance,
   and settling fails a refund instead of calling the gateway when the books could not record it.
   The rule that came out of it: business **policies** belong to the policy layer, but data
   **invariants** belong to the service, whatever sits above it.
4. **Observability.** `request_id`, `run_id`, `tool` and `event_id` on every line; one JSON pipeline
   for structlog and the standard library; a structured access log. **Found by a test:** the HTTP
   client's own log line printed `token=…` from a URL; redaction now masks `key=value` secrets
   inside any string, and client request lines are quieted.
5. **Module boundaries.** Seven import-linter contracts in `make lint` turn architectural claims
   into checks, e.g. "the model layer cannot import anything that writes" and "no workflow reads
   retrieval" (the benchmark comparison relies on the second). A deliberate violation was caught
   with its import line.
6. **Concurrency negative control.** The payment race runs again with the row lock removed. The
   loser then gets `VERSION_CONFLICT` from the optimistic version check instead of the clean
   business refusal. So the test does detect a missing lock, and a second layer still protects
   the money.
7. **Latency profile** (`benchmark/reports/latency-20261121-1954.md`). Config A: p50 0.13 s per
   scenario-run, tool calls 2–19 ms. Config C on held-out: p50 3.2 s with about 2 model calls. On
   the local 3B model, the model is roughly 95 % of C's latency; the control layer is cheap.
   (C's graph overhead without a model was not measured: the owner chose not to run it.)

```mermaid
flowchart TB
  M["Model output (untrusted)"] --> V["Schema validation"]
  V --> R["RBAC (as the human)"]
  R --> P["Policy engine (business rules, approvals)"]
  P --> S["Service invariants (Phase 7: refund ≤ refundable, credit ≤ outstanding)"]
  S --> G{"Money leaves?"}
  G -- "only if Txn 2 can record it" --> GW["Gateway (idempotency key)"]
  S --> DB["Database CHECKs and version column (last line)"]
```

*Figure 13.2 — The layers a write passes after Phase 7. Each one protects what it owns, so removing
the one above (as Config B does with the policy engine) cannot make the books wrong.*

## 13.12 Overload: answer fast, never hang (Phase 11)

The owner's request (2026-11-22): "when site is overloaded gives error and do not work properly,
404, 403 etc". Before Phase 11 the API had rate limits but nothing else, and a check found four
ways a busy or broken server failed badly:

- an exhausted connection pool waited SQLAlchemy's default **30 s**, then raised its own
  `TimeoutError`, which no handler mapped: a **500**;
- the rate limiter's counters live in PostgreSQL and run in **middleware**, which sits outside
  FastAPI's exception handlers, so a database outage there was a **bare 500**;
- nothing capped concurrent requests, so a flood queued until clients timed out;
- with the API stopped, Caddy answered a blank **502**.

The answer is layers, each giving the same problem+json shape with `Retry-After` (so the
dashboard can say "try again in N s", Chapter 15 §15.4):

```mermaid
flowchart LR
  R["Request"] --> CY{"Caddy: API reachable within 5 s?"}
  CY -- "no" --> E1["503 SERVICE_UNAVAILABLE, Retry-After 10"]
  CY -- "yes" --> UV{"uvicorn: under 200 connections per worker?"}
  UV -- "no" --> E2["plain 503, turned by Caddy into 503 OVERLOADED"]
  UV -- "yes" --> G{"guard: a slot free within 2 s (32 per worker)?"}
  G -- "no" --> E3["503 OVERLOADED, Retry-After 5"]
  G -- "yes" --> RL{"rate limit (per user / IP)"}
  RL -- "over" --> E4["429 RATE_LIMITED, Retry-After"]
  RL -- "counters unavailable" --> E5["503 DEPENDENCY_UNAVAILABLE"]
  RL -- "ok" --> H["handler: pool wait ≤ 5 s, statement ≤ 15 s, else 503"]
```

*Figure 13.3 — Where an overloaded or broken request is refused, and how it is answered.*

**The concurrency guard** (`backend/app/api/overload.py`) is a semaphore per worker. A request
that finds no free slot **waits briefly** (2 s, so a burst is absorbed), then gets `503 OVERLOADED`.
Waiting a little and then refusing is the point: queueing forever turns overload into timeouts for
everyone, refusing at once turns every burst into errors. Liveness and readiness probes skip the
guard, so a busy server is not restarted by its own health check (§13.13, question 5).

**Timeouts at the database.** `get_engine` sets `pool_timeout` (5 s) and, for the application role
only, PostgreSQL's `statement_timeout` (15 s); migrations run as the owner and are not limited.
A cancelled query is an `OperationalError` and a pool timeout a `TimeoutError`; both map to a 503.

**Measured** (RUNBOOK §10; `scripts/load_test.py`; production Caddyfile, 2 API workers, everything
on 4 shared laptop cores): 145–183 dashboard reads per second, p95 87–376 ms at 10–40 concurrent
users, **0 errors**; 300 concurrent without back-off: 0 errors (requests queued under 2 s);
with the guard deliberately set tiny, 161 requests refused as `503 OVERLOADED`, every one with
`Retry-After`; with uvicorn's limit set to 3, 1,012 refusals turned into problem+json by Caddy.
An 800-concurrent flood was limited by the load generator (one Python process on the same cores),
not the server, whose own timings stayed under 2 s; that is stated, not hidden.

Tests: `backend/tests/test_overload.py` (8: saturation and recovery, burst absorbed, pool
exhaustion, statement timeout, every 503 has `Retry-After`, rate-limit store down). The
pool-exhaustion test has a negative control: with its handler removed it fails. CI's production
job stops the API container and checks the typed 503 while pages still load, and sends a body over
1 MB to check the 413.

## 13.13 Interview questions for this chapter

1. *Why add jitter to exponential backoff?* Clients that failed at the same moment would otherwise
   retry at the same moments, synchronizing load spikes. Randomizing spreads them out.
2. *Which errors should not be retried?* Decisions and permanent errors: validation failures,
   policy denials, permission errors, unique violations. Retrying a decision repeats it and wastes
   budget.
3. *How do you make a refund safe when the payment provider cannot join your transaction?* Commit
   an intermediate `processing` state, call the provider with an idempotency key derived from the
   refund, then commit `processed`. Recovery re-calls with the same key. The provider returns the
   original result instead of paying again.
4. *Why is the workflow run not one big transaction?* It includes LLM calls, human approvals that
   can take days, and external calls. Holding a database transaction (and its locks) across those
   is impossible or harmful. Steps commit individually and the run's persisted state ties them
   together.
5. *What is the difference between liveness and readiness probes?* Liveness: is the process alive?
   Failing it means restart. Readiness: can it serve now? Failing it means stop routing traffic.
   Mixing them makes dependency outages cause restart loops.
6. *Your failure tests passed, so why did Phase 7 still find bugs?* The earlier tests asserted run
   statuses. Asserting the exact database effect, and killing the process at named points, showed
   a failed run with no error code, a database outage with no escalation, and a recovered run
   reporting a paid refund as failed.
7. *How do you know your race test would catch a missing lock?* A negative control: remove the lock,
   hold both transactions between read and write, and check the test's assertion breaks. It did:
   the version check caught the lost update instead of the clean refusal.
8. *What is the difference between a policy and an invariant in your design?* A policy is a business
   rule that may change (approval limits, return window) and lives in the policy engine. An
   invariant must always hold (never refund more than was paid) and is enforced by the service and
   the database, so no caller can break it, even one with no policy layer.
9. *What should an overloaded API do?* Answer fast and honestly: a short wait for a slot absorbs
   bursts, then `503` with `Retry-After`, not a hang; clients back off by the header. Put timeouts
   on everything that can wait (pool, statements, upstream dial), and check that errors raised in
   middleware are mapped too, since exception handlers do not cover middleware.
