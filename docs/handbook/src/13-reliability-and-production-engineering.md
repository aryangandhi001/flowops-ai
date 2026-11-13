# 13. Reliability and Production Engineering

> **Chapter status.** Partially written. The reliability mechanisms that live in the database
> and the API skeleton are **Implemented · Tested** and explained here. The runtime mechanisms
> (retries, backoff, timeouts, compensation, the outbox worker, the gateway reconciler, fault
> injection) are **Planned** for Phases 3 and 7. Each subsection states which is which. The
> failure-scenario walkthroughs with real test evidence are added in Phase 7.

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
| Request | `Idempotency-Key` header, unique per actor, plus a request hash to detect key reuse with a different body | Constraint **Implemented · Tested**; API logic Planned |
| Operation | Deterministic key `sha256(run_id, step, tool, canonical_args)`; unique among *succeeded* executions | Constraint **Implemented · Tested**; executor Planned |
| Business | Natural unique constraints: one invoice per order, one live refund per ticket, one replacement per ticket, unique bank reference, one open lead per company + product | **Implemented · Tested** |

**Common mistake.** Relying only on request keys. Two *different* requests (two agents handling
the same complaint) carry different keys and would both succeed. Only business-level uniqueness
stops them.

## 13.3 Retries, exponential backoff, jitter, timeouts (Planned)

**Definitions.** A *retry* repeats a failed operation. *Exponential backoff* waits
$d_n = d_0 \cdot 2^n$ before attempt $n$, so a struggling dependency gets progressively more
room. *Jitter* randomizes the wait (e.g. uniformly in $[0, d_n]$, "full jitter") so that many
clients that failed together do not retry together, which would recreate the overload
(the *thundering herd*). A *timeout* bounds how long one attempt may take. Without one, a hung
dependency holds resources forever.

**Planned settings** (`05` §6, `01` §8): LLM calls time out at 30 s with at most 2 retries; the
whole run has a 120 s wall-clock budget, excluding approval waits; database serialization
failures (`40001`) and deadlocks (`40P01`) are retried at most 3 times; outbox events are retried
with backoff and dead-lettered after 5 attempts. **Only transient errors are retried.** A policy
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

- **One tool execution = one transaction** (Planned): business write + tool-execution record +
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

## 13.6 Compensating actions (Planned)

When a later step fails, the system must leave a state that is **consistent and explainable**,
not necessarily "as if nothing happened" (`03` §4):

| Situation | Strategy |
|---|---|
| Step N fails transiently | Retry step N with its operation key; earlier steps are already correct |
| Order created, invoicing keeps failing | Order stays; event dead-lettered; escalation `event_dead_lettered` |
| Order created for a customer later found on credit hold | Compensate: `cancel_order` (its own audited tool call) + escalation |
| Replacement created, ticket resolution fails verification | Compensate: cancel the replacement; ticket escalated |
| Gateway paid, paired credit note fails | **No automatic compensation** (money moved). Refund stays `processing`; reconciler completes it, or escalation `verification_failed` |
| Approval rejected after earlier steps | Refund `rejected`; ticket back to `in_progress` |

A compensation is a new fact (a cancellation), never a deletion. Some effects cannot be undone by
software, and the honest response to those is detection plus human review.

## 13.7 Concurrency and database consistency

Implemented: optimistic `version` columns on mutable entities (`StaleDataError` instead of lost
updates); unique and partial unique indexes for every "only one of these" rule; CHECK constraints
for every money invariant. Planned: `SELECT … FOR UPDATE` on money rows with consistent lock
ordering; conditional `UPDATE … WHERE status='approved' RETURNING id` for single-use approvals;
`FOR UPDATE SKIP LOCKED` for the outbox; concurrency tests with real threads against PostgreSQL
(Phase 3 exit criteria). Chapter 4 §4.7 explains each.

## 13.8 Observability

| Signal | Status |
|---|---|
| Structured JSON logs with redaction in the pipeline | **Implemented · Tested** (`observability/logging.py`) |
| Liveness vs readiness (`/healthz` vs `/readyz` with migration-revision check) | **Implemented · Tested** |
| PostgreSQL slow-query log (`log_min_duration_statement = 500` ms) | **Implemented** (`scripts/db.sh init`) |
| `run_id` / `trace_id` correlation in logs | Planned (Phase 7); `merge_contextvars` is already in the pipeline |
| Execution trace in the database: `workflow_steps`, `tool_executions`, `llm_calls` | Tables **Implemented · Tested**; writers Planned |
| Token and cost accounting per LLM call | Columns exist; Planned (Phase 4) |
| `/metrics/summary` endpoint | Planned (Phase 7) |
| OpenTelemetry export | `STRETCH` |
| uvicorn access log as JSON | Not yet (it is plain text); Phase 7 |

**Why traces live in PostgreSQL.** The trace is evidence: the dashboard renders it and the
benchmark grades it. Keeping it next to the business data makes it queryable with SQL and lets
one transaction write the business change and its trace together.

**Why liveness and readiness are separate.** An orchestrator restarts a process whose liveness
check fails. If liveness touched the database, a database outage would trigger pointless restart
loops of a healthy process. Readiness answers a different question, whether the process can serve
right now, and it also catches deploying code against an unmigrated database.

## 13.9 Failure scenarios (to be traced in Phase 7)

Phase 7's exit criterion is a test for each failure in the specification's list (LLM timeout,
invalid output, tool failure, database connection failure, missing customer, ambiguous invoice
match, duplicate request, policy rejection, approval rejection, retry exhaustion). Each test
asserts both the final run status *and* the database state. Each scenario will be explained
here with its recovery path and test. The design matrix is `01` §8.4.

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

*Figure 13.1 — Failure recovery decision flow (**Planned** design). A failed step is never reported
as a successful business action (required test #8 of Phase 3).*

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

## 13.11 Interview questions for this chapter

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
