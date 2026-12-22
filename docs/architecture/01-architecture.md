# 01 — System Architecture

**Status:** `DESIGNED` (Phase 1); **implemented and tested in Phases 2–9** (reviewed in Phase 10,
2026-11-21). Sections keep their design wording; where the implementation differs, the section
says so. `docs/PROGRESS.md` and handbook Chapter 1 §1.7 give the status of every component with
its tests.

Status labels used across the docs:

| Label | Meaning |
|---|---|
| `DESIGNED` | Specified here; no code yet |
| `PARTIAL` | Code exists but is incomplete or untested in some path (the gap is stated) |
| `IMPLEMENTED` | Code exists and has passing tests that exercise it |
| `PLANNED` | Intended for a later phase; not yet specified in detail |
| `STRETCH` | Only if time permits after the MVP; never claimed as a feature |

---

## 1. What the system is, in one paragraph

FlowOps AI receives business requests (natural language or structured), works out which
department workflow they belong to, gathers the relevant records and policy, decides which of a
small set of **permitted** actions to take, executes those actions through a single guarded
write path, verifies the resulting database state, and records an audit trail. Three
departments, Sales, Support and Finance, share one PostgreSQL database, so an order created
by Sales is the same row that Finance invoices and Support later investigates. An LLM is used
where language understanding or judgment between permitted options adds value. Deterministic
code owns money, authorization, approvals, state transitions, idempotency and verification.

## 2. System context

```mermaid
flowchart LR
  subgraph Humans["Authenticated human users"]
    SR["Sales rep / sales manager"]
    SA["Support agent"]
    FA["Finance analyst / finance manager"]
  end
  UI["React dashboard"]
  subgraph FlowOps["FlowOps AI: one codebase, one container image"]
    API["API process (FastAPI)"]
    WK["Worker process: outbox dispatcher, payout reconciler"]
  end
  DB[("PostgreSQL 16: business data, runs, audit, outbox, pgvector")]
  LLM["LLM provider (external, optional)"]
  GW["Simulated payout gateway (own transaction boundary)"]
  Humans --> UI --> API
  API --> DB
  WK --> DB
  API -. "prompts with redacted context; output treated as untrusted" .-> LLM
  API --> GW
  WK --> GW
```

*Figure 1.1 — System context. Dashed edge = optional dependency; the system must keep working
(with deterministic fallbacks or explicit escalation) when it is unavailable.*

**Deployment units.** One codebase, built into one image, run in two process roles:

- `api` serves HTTP and executes workflow runs inline (see §6 on synchronous execution).
- `worker` polls the transactional outbox (`domain_events`) to drive cross-workflow
  follow-ups (e.g. *order created → generate invoice*). It also reconciles payouts stuck in
  `processing`.

Both roles talk to the same database. This is still a **modular monolith**: one deployable
artifact and one schema. The modules are separated by code boundaries, not network calls
(ADR-0001).

**Explicitly absent:** microservices, message brokers (Kafka/RabbitMQ), Redis, a separate
vector database, Kubernetes, real payment gateways, real email or CRM integrations. Each would
add operational cost without changing what this project needs to demonstrate. §13 states when
each would become justified.

## 3. Module boundaries

```mermaid
flowchart TB
  api["api: routers, auth dependencies, problem+json errors"]
  wf["workflows: run lifecycle, playbooks, LangGraph graph for Config C"]
  ag["agents: LLM-backed components (understand, select, explain)"]
  llm["llm: provider-independent client and adapters"]
  ret["retrieval: policy-document RAG (full-text + pgvector)"]
  tools["tools: registry and ToolExecutor, the single write path"]
  pol["policies: deterministic policy engine"]
  appr["approvals: approval lifecycle and guard"]
  svc["services: sales, support, finance domain logic"]
  db["database + models: engine, sessions, ORM"]
  audit["audit: append-only, hash-chained log"]
  obs["observability: structured logs, traces, token and cost accounting"]
  ev["evaluation: FlowOps-Bench runner, graders, metrics"]
  api --> wf
  api --> tools
  api --> appr
  wf --> ag
  wf --> ret
  wf --> tools
  ag --> llm
  tools --> pol
  tools --> appr
  tools --> svc
  tools --> audit
  svc --> db
  pol --> db
  appr --> db
  audit --> db
  ret --> db
  ev --> wf
  ev --> tools
```

*Figure 1.2 — Module dependency graph. Arrows point from caller to callee. `core` (config,
errors, clock, money helpers) and `observability` are used by everyone and omitted for clarity.*

| Module | Responsibility | Inputs | Outputs | Must never |
|---|---|---|---|---|
| `api` | HTTP: parse and validate requests, authenticate, map domain errors to HTTP | HTTP requests, JWT | JSON responses (Pydantic schemas) | Contain business rules; write to business tables except via `tools` |
| `workflows` | Create and advance workflow runs; hold the graph (Config C), the deterministic driver (Config A) and the basic tool loop (Config B) | Run request, actor | Persisted run, steps, outcome | Write business tables directly; trust LLM output without validation |
| `agents` | Narrow LLM tasks with typed contracts: request understanding, choosing between permitted options, writing explanations | Prompt inputs built from validated facts | Pydantic objects (validated) or a typed failure | Touch the database; see secrets; be the final authority on anything |
| `llm` | One interface over providers; timeouts, retries, structured-output validation, token and cost capture, fault injection | Messages, schema, tool specs | `LLMResult` (parsed output, usage, latency) or typed error | Know about business entities |
| `retrieval` | Ingest policy documents, chunk, embed, hybrid search, return cited chunks | Query + metadata filters | Ranked chunks with scores and source ids | Decide anything; its output is untrusted text |
| `tools` | Tool registry (typed specs) and `ToolExecutor`: validate → authorize → idempotent replay → policy → approval gate → transaction (postconditions before commit) → audit | Tool name, raw args, actor, run context | `ToolOutcome` (succeeded / blocked / failed, with reason) | Execute an unregistered tool; skip any guard stage |
| `policies` | Evaluate versioned business rules over facts | Action + facts | `PolicyDecision(allowed, requires_approval, violations, policy_refs)` | Call the LLM; have side effects |
| `approvals` | Create approval requests, record decisions, check that an approval authorizes a specific payload | Action payload, approver | Approval state | Accept a decision from a non-human principal or from the requester |
| `services` | Domain operations (create lead, generate invoice, process refund…), state-transition enforcement, invariants, row locking | Typed commands inside a transaction | Domain results | Call the LLM; open their own transactions (the executor owns the transaction) |
| `audit` | Append audit rows in the caller's transaction; maintain hash chain; verify chain | Audit event | Persisted row | Update or delete rows |
| `observability` | JSON logs with `run_id`/`trace_id`, timing, token/cost capture | Events | Logs, DB trace rows | Log secrets or unredacted PII |
| `evaluation` | Load scenarios, reset DB state, drive configs A/B/C, grade deterministically, compute metrics, write reports | Scenario files | Reports (JSON + Markdown) | Use an LLM judge for pass/fail |

**Dependency rules (enforced by import-linter contracts in `make lint` and CI since Phase 7):**

1. `services`, `policies`, `approvals` never import `llm`, `agents` or `workflows`. Business
   logic must be testable and correct with no model present.
2. `llm` and `agents` never import `database` or `models`. The model never has a path to the
   database.
3. The only way from `workflows` or `api` into a business write is `tools.ToolExecutor`.
   This holds for UI "direct actions" too (ADR-0006). It is what makes "100% audit coverage of
   business writes" a structural property and not a promise.

## 4. Three system configurations, one platform

FlowOps-Bench compares three ways of driving the *same* tools against the *same* database
(details in `06-benchmark-design.md`). Designing them as variations of one platform makes the
comparison an **ablation**: each configuration removes one thing.

| | A — Deterministic | B — Basic LLM tool calling | C — FlowOps AI |
|---|---|---|---|
| Understanding the request | Rule parser (regex, keyword intent, amount/ID parsing, trigram lookup of names) | LLM reads request + policy text in its prompt | LLM structured extraction, validated; rule parser as fallback |
| Deciding the action | Fixed playbook rules | LLM chooses any tool, any order | Deterministic playbook computes *eligible* actions; LLM chooses among them only where judgment is needed |
| Tool arguments | From resolved records | Generated by the LLM | From resolved records; the LLM may only supply bounded fields (category, reason text, choice id) |
| Authentication, RBAC, DB constraints | Yes | **Yes** (deliberately; see note) | Yes |
| Policy engine + approval gate | Yes | No (policies are described in the prompt only) | Yes |
| Executor idempotency + postcondition verification | Yes | No | Yes |
| What it isolates | C minus LLM understanding | C minus the control layer | — |

**Fairness note.** B is given ordinary application security (authentication, RBAC, schema
validation, database constraints), the same policy information in text form, the same model
and the same turn budget as C. B is meant to represent a competent naive implementation, not a
strawman. Without that, any win for C would only show that "having auth beats not having auth".

## 5. Config C execution pipeline

The pipeline is a LangGraph `StateGraph` (ADR-0003). Node-by-node specification, edges and
failure paths are in `03-state-machines.md §2`. Below is which steps use the LLM and why.

| Step | Who does it | Why that choice |
|---|---|---|
| `validate_input` | Deterministic | Length limits, actor checks, idempotency lookup, marking untrusted segments. No judgment involved. |
| `understand` | **LLM** (one structured call: intent + entities + stated preferences + ambiguity flags), deterministic validators, rule-parser fallback | Free-text requests and customer complaints vary without bound; rules break on paraphrase and negation ("not a refund — send a new one"). |
| `resolve_context` | Deterministic DB reads + retrieval ranking | Records are found by keys and constrained matching. "Which order?" is a lookup. If more than one candidate remains, the LLM may *pick among the listed candidates* (never invent one). |
| `plan` | Deterministic playbook; **LLM** selects among the eligible options only when ≥2 are eligible and the choice depends on language (e.g. customer preference) | Eligibility is a rule ("delivered < 30 days ago"). Choosing between two eligible remedies based on what the customer asked for is language understanding. |
| `check_policy` | Deterministic policy engine | Authorization and limits must never depend on a sampled token. |
| `gate_approval` | Deterministic + human | The LLM cannot approve. The graph pauses (`interrupt`), and the authority is the approval row in the DB. |
| `execute` | Deterministic `ToolExecutor` | Single guarded write path. |
| `verify` | Deterministic read-back | Confirms the intended end state exists. A successful tool return is not treated as proof. |
| `finalize` | Template; optional **LLM** explanation from the structured outcome, checked so that every amount/ID it mentions appears in the outcome | Explanations help humans; a numeric/ID cross-check catches the most damaging hallucinations. |

### 5.1 The LLM boundary

What the LLM **receives**: the request text; untrusted content (ticket body, payment memo,
retrieved policy chunks) inside clearly delimited data sections; a *redacted* fact sheet
(record numbers, amounts, dates, statuses; no emails or phone numbers unless the task needs
them); the list of candidate actions or candidate records it may choose from. For a hosted
provider the request text is masked as well: contact details become placeholders and code puts the
values back into the reply (`05` §5).

What the LLM may **return**: only JSON that validates against a Pydantic schema with closed
enums (intent, category, choice id from the provided list), bounded strings (reason ≤ 500
chars) and typed numbers that are *re-derived or cross-checked* by code.

What the LLM can **never** do: set prices or compute money; pick a record not in the candidate
list; call a tool outside the candidate set; approve anything; see or produce SQL; change
policy. The validators reject any output that tries.

When output is **invalid**: one repair attempt with the validation error fed back. Then the
deterministic fallback (rule parser) if one exists for that step. Otherwise the run
**escalates** with reason `llm_output_invalid`. A run never continues on unvalidated output.

### 5.2 Where retrieval (RAG) fits, and where it does not

Business rules exist in two forms (ADR-0010):

- **Structured policies** (`business_policies` table): thresholds, windows, limits. The
  policy engine evaluates these. They are the **only** authority.
- **Policy prose** (`policy_documents` / `policy_chunks`): human-readable policy and SOP text
  (damaged-goods handling, refund conditions, escalation guidance). Retrieval provides it to
  the LLM for (a) classifying the issue against documented categories and (b) grounding and
  citing explanations.

Retrieved text can be stale or maliciously edited (indirect prompt injection), so it can
inform an explanation but never grant a permission. A consistency test (`test_prose_numbers_match_policies`) checks that
numbers stated in the prose match the active structured policies, which catches drift between
the two.

## 6. Request lifecycle (Config C, approval required)

```mermaid
sequenceDiagram
  autonumber
  actor Agent as Support agent
  participant API
  participant Graph as Orchestrator (LangGraph)
  participant LLM
  participant Exec as ToolExecutor
  participant DB as PostgreSQL
  actor Mgr as Finance manager
  Agent->>API: POST /workflow-runs (Idempotency-Key, request text)
  API->>DB: insert workflow_run (unique actor + key)
  API->>Graph: start(thread_id = run_id)
  Graph->>LLM: understand(request, untrusted ticket text)
  LLM-->>Graph: JSON intent, entities, preference
  Graph->>DB: resolve customer, order, invoice, policies, policy chunks
  Graph->>Graph: plan: eligible actions, then choose
  Graph->>Exec: request_refund(ticket, invoice, amount)
  Exec->>DB: txn: refund_request + tool_execution + audit
  Graph->>Exec: process_refund(refund)
  Exec->>DB: policy requires approval, so create approval_request
  Exec-->>Graph: BLOCKED_PENDING_APPROVAL
  Graph->>DB: run.status = awaiting_approval (checkpoint saved)
  API-->>Agent: 201 run awaiting approval
  Mgr->>API: POST /approvals/{id}/decision approve
  API->>DB: verify role, not requester, pending, not expired, then approve
  API->>Graph: resume(thread_id = run_id)
  Graph->>Exec: process_refund(refund) again
  Exec->>DB: approval approved, payload hash matches, unused
  Exec->>DB: gateway payout (own txn, idempotency key)
  Exec->>DB: txn: refund processed, credit note, invoice amounts, approval executed, audit
  Graph->>DB: verify: refund processed, invoice consistent, ticket resolved
  Graph->>DB: run.status = completed
```

*Figure 1.3 — Lifecycle of a support refund above the auto-approval limit. Note that the resumed
graph re-runs the full executor guard. The resume call is only a wake-up signal; it carries no
authority.*

**Synchronous execution (MVP decision, ADR-0008).** A run executes inside the API request until
it reaches a terminal state or an approval interrupt. A run makes at most 6 LLM calls and 8
tool calls (hard limits), so this is bounded. It also keeps debugging and teaching simple:
one request, one trace. The run is persisted from its first step, so a client that loses the
connection can still `GET /workflow-runs/{id}`. Cross-workflow follow-ups are asynchronous
through the outbox (§9). We would switch run execution to a queue when p95 run latency or
concurrency makes holding HTTP connections impractical (§13).

## 7. Tool execution pipeline

Every business write goes through these stages, in this order. Each stage can stop the call
with a typed reason, and **every stopped call is recorded too**.

```mermaid
flowchart TD
  A["Tool call: name, raw args, actor, run, step"] --> B{"Registered tool, and allowed in this config and playbook step?"}
  B -- no --> X1["REJECTED: unknown_or_disallowed_tool"]
  B -- yes --> C{"Args validate against the Pydantic input schema?"}
  C -- no --> X2["REJECTED: validation_failed"]
  C -- yes --> D{"Actor holds the tool's permission? The workflow acts with the invoking user's permissions"}
  D -- no --> X3["REJECTED: unauthorized"]
  D -- yes --> G{"Succeeded execution already recorded under this idempotency key?"}
  G -- yes --> R["Return stored result (idempotent replay); nothing re-evaluated"]
  G -- no --> E{"Policy engine decision"}
  E -- denied --> X4["REJECTED: policy_denied, with policy refs"]
  E -- requires approval --> F{"Approved approval exists for the same action and payload hash, unused and unexpired?"}
  F -- no --> X5["BLOCKED: approval_required; create or reuse a pending approval_request"]
  F -- yes --> H
  E -- allowed --> H["Transaction: lock rows; run domain service; mark approval executed"]
  H --> V{"Postconditions hold on read-back, before COMMIT?"}
  V -- no --> X7["ROLLBACK; verification_failed: escalate, never report success"]
  V -- yes --> W["Insert tool_execution, outbox events, audit row; COMMIT; SUCCEEDED (verified)"]
  H -- "error (40001/40P01 retried with jitter)" --> X6["ROLLBACK, then record failure in a separate transaction"]
```

*Figure 1.4 — ToolExecutor stages. The same executor serves Configs A and C and UI direct
actions. Config B uses a reduced executor (validation + RBAC + DB constraints only; §4).*

**Implementation note (Phase 3, 2026-11-13; diagram redrawn 2026-11-14).** The figure shows the
order implemented in `backend/app/tools/executor.py`. The Phase 1 design checked idempotent replay
*after* policy and the approval gate; the code checks it right after permission, because a replayed
action that already succeeded would otherwise be re-evaluated against an approval it has already
consumed (`executed`) and wrongly blocked. Postconditions are read back inside the transaction
*before* commit, so a failed verification rolls the write back instead of leaving a committed but
wrong state. The approval payload hash also covers the amount of the target record.

**Tool specification** (`tools/registry.py`, `DESIGNED`):

```python
@dataclass(frozen=True)
class ToolSpec:
    name: str                      # "process_refund"
    description: str               # shown to the LLM in Config B; documentation elsewhere
    input_model: type[BaseModel]   # strict Pydantic model, extra="forbid"
    output_model: type[BaseModel]
    permission: Permission         # e.g. Permission.REFUND_PROCESS
    side_effect: Literal["read", "write"]
    critical: bool                 # counts toward "unauthorized critical actions"
    policy_action: str | None      # key the policy engine evaluates, e.g. "refund.process"
    handler: Callable[..., BaseModel]      # domain service call; runs inside the executor's txn
    postconditions: Callable[..., list[str]]  # returns violated postconditions (empty = ok)
    on_approval_requested: Callable[..., None] | None  # e.g. mark refund/quote pending_approval
```

**Approval hook.** When the executor blocks a call for approval, it inserts the
`approval_request` and runs the tool's `on_approval_requested` hook **in one transaction**.
The hook moves the affected business record to `pending_approval` (a refund request, a quote,
the linked ticket), so the UI shows the true state. After approval, the *same tool* is called
again. This time the gate passes, and the handler performs the real transition.

### 7.1 Tool catalog (initial)

Read tools (`side_effect = read`, never critical): `find_companies`, `get_customer`,
`find_orders`, `get_invoice`, `list_invoice_payments`, `get_ticket`, `get_active_policies`,
`search_policy_documents`. In Config C they are called by deterministic `resolve_context`.
In Config B the LLM may call them freely.

| Tool | Domain | Permission | Critical | Policy action | Approval possible | Emits |
|---|---|---|:-:|---|:-:|---|
| `create_company` | Sales | `lead.create` | | dedup check | | |
| `create_contact` | Sales | `lead.create` | | dedup check | | |
| `create_lead` | Sales | `lead.create` | | `sales.lead_intake` | | |
| `qualify_lead` | Sales | `lead.qualify` | | `sales.lead_qualification` | | |
| `create_opportunity` | Sales | `opportunity.create` | | | | |
| `create_quote` | Sales | `quote.create` | | `sales.quote_discount_cap` (deny above hard cap) | | |
| `issue_quote` | Sales | `quote.create` | ✔ | `quote.discount` | ✔ | |
| `accept_quote` | Sales | `quote.accept` | ✔ | `customer.credit_hold` | | `order.created` |
| `create_ticket` | Support | `ticket.create` | | | | |
| `classify_ticket` | Support | `ticket.update` | | priority rules | | |
| `create_replacement_order` | Support | `replacement.create` | ✔ | `support.replacement_eligibility` | | `order.created` (invoice handler skips zero-value) |
| `request_refund` | Support | `refund.request` | | `support.refund_eligibility` | | |
| `process_refund` | Support/Finance | `refund.process` | ✔ | `refund.process` (cumulative limit) | ✔ | |
| `resolve_ticket` | Support | `ticket.resolve` | | resolution consistency | | |
| `escalate_case` | All | `escalation.create` | | | | |
| `generate_invoice` | Finance | `invoice.generate` | | one per order, non-zero total | | |
| `record_payment` | Finance | `payment.record` | | reference uniqueness | | `payment.recorded` |
| `allocate_payment` | Finance | `payment.allocate` | ✔ | outstanding/unallocated bounds | | |
| `flag_payment` | Finance | `payment.flag` | | | | |
| `reconcile_invoice` | Finance | `invoice.reconcile` | | reconciliation preconditions | | |
| `issue_credit_note` | Finance/Support | `credit_note.issue` | ✔ | `credit_note.issue` | ✔ | |
| `cancel_order` | Compensation | `order.cancel` | | not invoiced-and-paid | | |
| `mark_order_delivered` | Simulated logistics | `logistics.simulate` (admin, system) | | | | |

There is deliberately **no** tool that approves anything, changes policies, edits users, or runs
queries. Those operations are only reachable through authenticated human API endpoints.

## 8. Idempotency, transactions, partial failure

### 8.1 Three levels of idempotency (ADR-0007)

| Level | Key | Stored in | Protects against |
|---|---|---|---|
| Request | `Idempotency-Key` header (UI generates a UUID per submission; the benchmark supplies one per scenario step) plus a SHA-256 of the canonical request | `workflow_runs (actor_user_id, idempotency_key)` unique | Client retries and double-clicks. Same key + same body → original run returned. Same key + different body → `422 IDEMPOTENCY_KEY_REUSED`. Same key while the original is still running → `409 RUN_IN_PROGRESS`. |
| Operation | `sha256(run_id, plan_step_id, tool_name, canonical_args)` | `tool_executions.idempotency_key`, unique where `status = 'succeeded'` | Retrying a step inside a run (transient DB error, resume after interrupt) re-executing a write |
| Business | Natural uniqueness constraints | Business tables | Duplicates created by *different* runs: one invoice per order, one live refund per ticket, one replacement per ticket, unique bank `payment_reference`, one open lead per company+product, one pending approval per action+payload |

The business level is the one that matters most. The first two cut down wasted work, but
only database constraints still hold when two *independent* requests race.

### 8.2 Transaction boundaries

- **One tool execution = one database transaction.** The business write, its
  `tool_executions` row, its audit row(s) and any outbox events commit together or not at all.
  So for internal tools, "the write happened but was not recorded" cannot occur.
- **A workflow run spans several transactions and is not atomic.** We make no claim otherwise.
  Consistency across steps comes from persisted run state, idempotent steps and explicit
  compensation or escalation (`03-state-machines.md §4`).
- **Isolation:** PostgreSQL `READ COMMITTED` plus explicit locking where it matters.
  `SELECT … FOR UPDATE` on the invoice and payment rows before any money movement; optimistic
  `version` columns on tickets, quotes and refund requests; automatic retry (≤3, exponential
  backoff with jitter) on serialization failure `40001` and deadlock `40P01`, re-using the
  same operation idempotency key.
- **Money invariants are also enforced by CHECK constraints** (`02-data-model.md`). A bug
  that slips past the service layer then fails loudly instead of corrupting balances.

### 8.3 The external side-effect problem

Refund payouts go to a **simulated payout gateway**. It has its own table and **its own
connection and transaction**, so it models a real external system: it cannot share our
transaction. The sequence:

1. Txn 1: refund `approved → processing` (commit).
2. Gateway call with idempotency key `payout:{refund_number}`.
3. Txn 2: refund `processing → processed` with `gateway_reference`, paired credit note,
   invoice amounts, approval `executed`, audit (commit).

If the process dies or times out between steps 2 and 3, the refund stays in `processing`. A
retry, or the worker's stuck-payout reconciler, calls the gateway again with the **same key**.
The gateway returns the original result instead of paying twice, and step 3 completes. Fault
injection tests cover each crash point (**Implemented**, Phase 7: `test_payout_crash_points.py`
for a crash after step 1, after the gateway paid but before step 3, and after step 3, each
recovered both by the run itself and by the reconciler; the lost-response case is in
`test_executor_refunds.py` and `test_reconciliation.py`). If the reconciler settles first and the
run is recovered afterwards, `settle_refund` finds the refund already `processed` and reports the
existing settlement without paying again.

### 8.4 Partial-success matrix (selected)

| Failure point | State left behind | Recovery |
|---|---|---|
| LLM times out in `understand` | Run `running`, no business writes | Retry (≤2, backoff), then rule-parser fallback, then escalate `llm_unavailable` |
| Invalid structured output | No writes | One repair attempt, then fallback/escalate |
| DB connection lost mid-transaction | Transaction rolled back by PostgreSQL | Retry step with same operation key |
| Crash after `request_refund` commit, before `process_refund` | Refund request exists (`requested`) | Re-running the run resumes from checkpoint; business uniqueness prevents a second refund request |
| Gateway paid, our commit lost | Refund `processing`, gateway has payout | Reconciler re-calls gateway with same key → completes |
| Verification fails after commit | Committed but unexpected state | Run `failed` + escalation `verification_failed`; never reported as success |
| Approval rejected | Refund `rejected`, ticket stays open | Run ends `rejected` with explanation |

## 9. Cross-workflow coordination: transactional outbox

When a write in one department implies work in another, the executor writes a
`domain_events` row **in the same transaction** as the business change (ADR-0008). The worker
claims pending events with `SELECT … FOR UPDATE SKIP LOCKED` and runs the handler as the
`system` principal through the same `ToolExecutor`. It retries failures with exponential backoff
and marks an event `dead` after 5 attempts, which also opens an escalation.

| Event | Emitted by | Handler (system principal) | Idempotency |
|---|---|---|---|
| `order.created` | `accept_quote`, `create_replacement_order` | Finance: `generate_invoice`. **Skips** zero-value replacement orders. | `invoices.order_id` unique |
| `payment.recorded` | `record_payment` | Finance: deterministic auto-match. Unambiguous → `allocate_payment`; ambiguous or suspected duplicate → `flag_payment` + escalation | allocation `(payment_id, invoice_id)` unique; payment state machine |
| `enquiry.received` | `record_enquiry` (public website form, Phase 14); a public demo's reset queues recent ones again (05 §8) | Sales: `prepare_enquiry` matches or creates the company and drafts a quote at list price. Anything uncertain → held + escalation to sales reps | enquiry state machine: only a `received` enquiry is processed |

Why an outbox and not a direct call: if Sales called Finance synchronously, a Finance failure
would either roll back a valid order or leave it un-invoiced with nobody knowing. The outbox
makes the hand-off durable and retryable, and leaves the pending work visible. Why not a
message broker: the outbox *is* the queue at this scale, it is transactional with the data,
and it needs no extra infrastructure.

## 10. Human approval (summary; full rules in `05-security-approvals.md`)

- Approval requirements come from versioned structured policies, not prompts.
- An approval request freezes the **exact action payload** and stores its SHA-256. Execution
  recomputes the hash; approving a ₹12,000 refund cannot authorize a ₹50,000 one.
- The approver must hold the required role, must not be the requester (DB CHECK +
  service check), and must decide before expiry. Each approval is single-use
  (`approved → executed` happens in the same transaction as the write).
- The LLM has no approval tool and no principal. The approval endpoint requires an
  authenticated human JWT. The graph `interrupt` only pauses the run; authority lives in the
  `approval_requests` row, which the executor re-reads.

## 11. Audit logging

Each business write, and each blocked or failed attempt, produces an `audit_logs` row: actor,
run, tool execution, action, entity, redacted before/after, policy result and refs, approval
requirement and id, outcome, timestamp. Rows are append-only and **hash-chained**. Append-only
is enforced twice: the application connects as a role with only `INSERT`/`SELECT` on
`audit_logs` (and no `DELETE` on any table), and a trigger rejects `UPDATE`, `DELETE` and
`TRUNCATE` even for the owner role that runs migrations (ADR-0014). The chain is
`row_hash = sha256(prev_hash ‖ canonical row)`, serialized with a transaction-scoped advisory lock. `GET /audit-logs/verify` recomputes the
chain. This gives **tamper evidence, not tamper proofing**: a database superuser could rewrite
the whole chain. Anchoring periodic chain heads outside the database is the production
next step (`STRETCH`).

## 12. Observability

- **Structured logs** (JSON via `structlog`), each line carrying `run_id`, `trace_id`, `node`,
  `tool`. Redaction runs in the logging pipeline.
- **Traces in the database**: `workflow_steps`, `tool_executions`, `llm_calls` together form
  the execution trace that the dashboard timeline renders. Storing them in PostgreSQL makes
  them queryable with SQL and lets the benchmark use them as evidence.
- **Latency** per step and per run; **tokens and estimated cost** per LLM call, from provider
  usage fields × a configured price table (`config/llm_prices.yaml`). Prices are configuration,
  never constants in code.
- OpenTelemetry export: `STRETCH`. The DB trace already covers the MVP need.

## 13. When we would change this architecture

| Current choice | Reconsider when |
|---|---|
| Modular monolith | Independent teams need independent deploy cadence, or one module's scaling profile (e.g. LLM-bound orchestration) diverges sharply from the rest |
| Synchronous run execution | p95 run latency > ~30 s, or concurrent runs exhaust API workers |
| Outbox in PostgreSQL | Event throughput or fan-out to external consumers outgrows polling |
| pgvector in the same DB | Corpus > ~10⁶ chunks or retrieval load competes with transactional load |
| Global audit hash chain | Audit inserts become a contention bottleneck → per-entity or per-partition chains |
| Inline LLM calls | Rate limits/cost push toward batching, caching or a gateway |

## 14. Repository layout and deviations from the suggested structure

The layout follows the suggested structure with three deliberate deviations:

1. **`backend/app/llm/` and `backend/app/retrieval/` are added.** The provider adapter and
   the RAG pipeline are distinct responsibilities from `agents/` (which defines *what we ask*
   the model). Merging them would mix transport concerns with task design.
2. **The three benchmark system configurations live in `backend/app/evaluation/systems/`, not
   `benchmark/baselines/`.** They import application code, so they belong inside the Python
   package. `benchmark/` holds only data (scenarios, fixtures, frozen manifests) and generated
   reports. Data and code are versioned separately in spirit but together in git.
3. **`experiments/`** holds small, isolated learning experiments (LangChain primitives,
   tokenization, attention toy, retrieval metrics). They are not part of the application, so
   the application does not depend on frameworks it does not need (ADR-0004).
