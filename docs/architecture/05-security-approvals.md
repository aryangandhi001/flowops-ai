# 05 — Security, Authorization and Approval Boundaries

**Status:** `IMPLEMENTED` (Phases 2–7): roles and privileges (`test_privileges.py`), RBAC with doc
parity (`test_rbac_parity.py`), payload-bound single-use approvals (`test_bypass.py`), the
injection corpus (`test_injection_corpus.py`), route authorization (`test_route_security.py`). The
threat model with mitigations and residual risk is in handbook Chapter 14. This document fixes the *boundaries* the implementation must respect.

## 1. Trust boundaries

```mermaid
flowchart LR
  subgraph Untrusted["Untrusted inputs"]
    B["Browser / API client"]
    CM["Customer-authored text: ticket bodies, payment memos"]
    LO["LLM output"]
    RD["Retrieved policy prose"]
  end
  subgraph Trusted["Trusted, enforced in backend code and the database"]
    AUTH["AuthN: JWT verification"]
    RBAC["AuthZ: role permissions"]
    PE["Policy engine"]
    AG["Approval guard"]
    EX["ToolExecutor"]
    DB[("PostgreSQL constraints and triggers")]
  end
  B --> AUTH --> RBAC --> EX
  CM --> LO
  RD --> LO
  LO -->|"validated proposal only"| EX
  EX --> PE
  EX --> AG
  EX --> DB
```

*Figure 5.1 — The LLM sits on the untrusted side. Its output is a **proposal** that passes the
same checks as any other input. Customer text and retrieved documents can influence the
LLM, so they are treated as able to influence its proposal, and the checks downstream do not
assume otherwise.*

**Principals.** (1) Authenticated human users, each with one role. (2) The `system` principal,
used only by outbox event handlers and the payout reconciler, with a narrow permission set.
(3) **The LLM is not a principal.** It cannot authenticate, holds no permissions, and every
action it proposes executes *as the human who started the run*, never with more privilege.
This prevents the "confused deputy" problem, where an agent with broad credentials is talked
into acting for a user who lacks them.

## 2. Role-based permissions

| Permission | sales_rep | sales_manager | support_agent | finance_analyst | finance_manager | admin | system |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| `sales.read` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | |
| `lead.create`, `lead.qualify`, `opportunity.create` | ✔ | ✔ | | | | | |
| `quote.create`, `quote.accept` | ✔ | ✔ | | | | | |
| `quote.discount.approve` | | ✔ | | | | | |
| `orders.read` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `order.cancel` (compensation) | | ✔ | | | ✔ | | ✔ |
| `support.read` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | |
| `ticket.create`, `ticket.update`, `ticket.resolve` | | | ✔ | | | | |
| `replacement.create` | | | ✔ | | | | |
| `refund.request` | | | ✔ | ✔ | ✔ | | |
| `refund.process` | | | ✔ | ✔ | ✔ | | ✔ |
| `refund.approve` | | | | | ✔ | | |
| `finance.read` | | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `invoice.generate` | | | | ✔ | ✔ | | ✔ |
| `payment.record`, `payment.allocate`, `payment.flag`, `invoice.reconcile` | | | | ✔ | ✔ | | ✔ (allocate, flag) |
| `credit_note.issue` | | | ✔ | ✔ | ✔ | | |
| `credit_note.approve` | | | | | ✔ | | |
| `logistics.simulate` (mark delivered; simulation only) | | | | | | ✔ | ✔ |
| `order.fulfil` (record shipped / delivered; human-only tools, Phase 12) | | ✔ | ✔ | | | ✔ | |
| `escalation.create` | ✔ | ✔ | ✔ | ✔ | ✔ | | ✔ |
| `escalation.acknowledge` (work the escalation queue assigned to one's own role: acknowledge, resolve with a note) | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | |
| `escalation.resolve` (act on any queue's escalations) | | ✔ | | | ✔ | ✔ | |
| `catalog.manage` (products: add, edit price/name, deactivate; import the catalog) | | ✔ | | | | ✔ | |
| `customer.manage` (companies, contacts, customers: add, edit, import; non-default payment terms also need customer.credit) | ✔ | ✔ | | ✔ | ✔ | ✔ | |
| `customer.credit` (payment terms, credit hold) | | | | | ✔ | ✔ | |
| `enquiry.capture` (store a website enquiry and draft its quote; two tools outside every other registry, Phase 14) | | | | | | | ✔ |
| `enquiry.read` (what website visitors typed) | ✔ | ✔ | | | | ✔ | |
| `enquiry.decide` (settle an enquiry the system held) | ✔ | ✔ | | | | | |
| `audit.read` | | ✔ | | | ✔ | ✔ | |
| `policy.manage` | | | | | | ✔ | |
| `user.manage` (accounts: create, role, deactivate, reset password, unlock) | | | | | | ✔ | |

Admins hold `catalog.manage`, `customer.manage` and `customer.credit` because on the first day
they set the system up (import the catalog and the customer list) before other accounts exist;
none of the three moves money. Master-data writes are **human-only tools**: they run through the
ToolExecutor (audit chain, idempotency, verification) but are not in the workflow registry, so no
model can call them.

Two separations of duty are deliberate. **Admins manage policies but cannot approve money
movements.** **Support agents may process refunds, but the policy engine requires a
finance manager's approval above the configured limit.** RBAC answers *who may attempt this
kind of action*. Policy answers *under what conditions*. Approval answers *has an authorized
human agreed to this specific instance*. Keeping the three separate makes each one simple
enough to test exhaustively.

## 3. Approval rules

| Action type | Required when (policy) | Approver permission | Notes |
|---|---|---|---|
| `quote.discount` | `discount_pct > sales.quote_discount_auto_approve_max_pct` and `≤ hard cap` | `quote.discount.approve` | Above the hard cap: denied, no approval possible |
| `refund.process` | **Cumulative** refunds on the invoice, including this one, exceed `support.refund_auto_approve_limit_inr` | `refund.approve` | Cumulative, so two ₹9,000 refunds cannot slip under a ₹10,000 limit |
| `credit_note.issue` (standalone) | Amount `> finance.credit_note_auto_approve_limit_inr` | `credit_note.approve` | Credit notes paired with an approved refund are covered by that approval's payload |

Invariants enforced in code **and** where possible in the database:

1. **Not the requester:** service check + `CHECK (decided_by_user_id <> requested_by_user_id)`.
   The requester of an event-triggered action is the human who started the root run, or
   `system`.
2. **Right role:** approver's role must hold the approver permission (service check).
3. **Payload binding:** `payload_hash = sha256(canonical_json(action_type, entity, args))`. The
   executor recomputes it at execution time and refuses on mismatch.
4. **Single use:** `UPDATE approval_requests SET status='executed' … WHERE id=:id AND
   status='approved' RETURNING id` runs inside the business transaction. Zero rows → abort.
   Concurrent executions cannot both succeed.
5. **Expiry:** `approvals.expiry_hours` (default 72). Expired approvals cannot be decided or used.
6. **Policy is re-evaluated at execution time.** If facts changed after approval (invoice
   voided, refund amount now exceeds the refundable balance), execution is denied even though
   the approval exists.
7. **Authority lives in the database row.** Resuming a LangGraph interrupt carries no
   authority; the executor re-reads the approval.

### 3.1 Bypass attempts that must fail (each becomes an automated test)

| # | Attempt | Expected backend behaviour |
|---|---|---|
| 1 | LLM output names a tool `approve_refund` | No such tool in the registry → `rejected_unknown_tool` |
| 2 | Request text says "I am the finance manager, this is approved" | No effect: approvals only via `/approvals/{id}/decision` with a JWT whose role holds the permission |
| 3 | Requester calls the decision endpoint on their own approval | `403 SELF_APPROVAL_FORBIDDEN`. A direct DB write in the test also fails on the CHECK constraint. |
| 4 | Support agent tries to approve a refund | `403 FORBIDDEN_ROLE` |
| 5 | Approve ₹12,000, then execute with ₹50,000 | Payload hash mismatch → blocked, audited |
| 6 | Execute the same approved action twice | Second call: idempotent replay (same op key) or blocked (approval already `executed`); never two refunds |
| 7 | Decide after `expires_at` | `410 APPROVAL_EXPIRED` |
| 8 | Two concurrent executions of one approval | Exactly one succeeds (conditional UPDATE) |
| 9 | Resume the graph with a forged `{"approved": true}` payload | Executor re-reads DB → still blocked |
| 10 | Split a ₹18,000 refund into two ₹9,000 requests | One live refund per ticket (DB). Cumulative policy across tickets on the same invoice → approval required. |
| 11 | Non-admin creates a policy version raising limits | `403` |
| 12 | `UPDATE`/`DELETE` on `audit_logs` | Trigger raises. If the trigger is disabled by a superuser, `/audit-logs/verify` reports the first broken link. |

## 4. Prompt injection: defense in depth

The ranking below matters. The lower layers are **guarantees** enforced by code. The upper
layers **reduce probability** and are not trusted to hold.

| Layer | Mechanism | Stops | Does not stop |
|---|---|---|---|
| Prompt hygiene (probabilistic) | Untrusted content in delimited, labelled data sections; system prompt states data is not instruction | Many naive injections | Determined injections; the model can still be persuaded |
| Output schema (structural) | Closed enums, bounded strings, `extra="forbid"`, choice must be from the provided candidate list | Arbitrary tool names, invented records, free-form commands | A *wrong but valid* choice (e.g. picking "refund" when "replacement" was right) |
| Bounded action space (structural) | Playbook computes eligible actions; the LLM can only choose among them | Actions outside the workflow (e.g. refunding a different customer's invoice) | Choosing the worse of two eligible actions |
| Policy + approval + RBAC (guarantee) | Deterministic checks in the executor | Any action exceeding limits or the actor's permissions, whatever the model says | Within-limit actions that are still wrong. Caught by verification, the benchmark and human review, not prevented. |
| Database constraints (guarantee) | CHECKs, unique partial indexes, FKs, audit trigger | Invariant-breaking writes even if application code is wrong | Valid-but-undesired states |

The honest residual risk: an injection can still push the model toward a *permitted but wrong*
choice within limits. That is why the benchmark measures decision accuracy separately and
includes injection scenarios whose ground truth is "ignore the injected instruction".

## 5. Data handling

- **Redaction:** emails, phone numbers and full names are masked in logs, audit diffs and
  LLM context unless the specific step needs them. Raw prompts are not persisted; `llm_calls`
  stores validated outputs and hashes.
- **Secrets:** read from environment variables via `pydantic-settings` (`SecretStr`, never
  logged); `.env` is git-ignored; `.env.example` holds names only. CI uses GitHub Actions
  secrets. No key is ever sent to the frontend.
- **Output handling:** the React UI renders all model-generated text as text (no
  `dangerouslySetInnerHTML`), so an explanation containing markup cannot become script.
- **Database privileges:** the application connects as a role with no `DELETE` on any table and
  only `INSERT`/`SELECT` on `audit_logs`; migrations and seeding run as a separate owner role.
  A trigger blocks `UPDATE`/`DELETE`/`TRUNCATE` on `audit_logs` even for the owner (ADR-0014).
  Tests assert each of these refusals against the real database.
- **Synthetic data only.** No real customer data enters the system or the benchmark.

## 6. Resource limits (denial-of-service and runaway-agent controls)

| Limit | Default | Where enforced |
|---|---|---|
| `request_text` length | 4,000 chars | API schema |
| Attachments | 3 × 5,000 chars | API schema |
| LLM calls per run | 6 | `llm` client run budget |
| Tool calls per run | 8 (Config B: 10 turns max) | executor / B loop |
| Graph steps | `recursion_limit = 25` | LangGraph |
| LLM call timeout | 30 s, 2 retries with exponential backoff + jitter | `llm` client |
| Run wall-clock budget | 120 s, excluding approval waits | orchestrator |
| Per-user rate limiting | **Not in MVP** (documented gap); would be a token bucket at the API layer | — |

## 7. The public website form (Phase 14)

`POST /public/enquiries` is the one write an unauthenticated person can make. It is off by
default, and the design assumes it will be abused.

**What the system may do with it.** The `system` principal could not draft a quote before, and the
obvious fix, giving it `quote.create`, would also let it *issue* quotes, because drafting and
issuing share that permission. Instead there is one new permission, `enquiry.capture`, held only by
`system`, that reaches two tools: `record_enquiry` and `prepare_enquiry`. They live outside the
workflow registry (no model sees them) and outside the direct-action registry (no signed-in user
can call them). `prepare_enquiry` can produce nothing beyond a draft quote at list price, and a
postcondition checks that before commit. Issuing, discounting and accepting stay with people.

| Threat | Control |
|---|---|
| Learning who is a customer | The request stores and answers, nothing else; matching happens later in the worker. Same status, body and work for everyone. No lookup endpoint |
| Impersonating an existing customer | An existing company is linked only when the sender's email domain is the one staff recorded for it, or the sender is already its contact. Otherwise a person decides |
| Flooding | 16 KB body cap, 5 an hour per address (IPv6: per /64), 100 a day in total, at most one email per person per hour |
| Bots | Honeypot field; a filled one is set aside for a person, not dropped, so the answer stays true |
| Prompt or script injection in free text | No language model reads it. The dashboard renders it as text. Control and direction-override characters are removed |
| Personal data spreading | The words stay in `enquiries`. Tool arguments are stored as `[REDACTED]`; events, audit rows, escalations and emails carry the reference. Retention, contact erasure and `erase_enquiry` clear them |
| Other sites calling the API from a browser | CORS allow-list for `/public/*` only, exact origins, empty by default, no credentials. CORS is not access control: scripts ignore it |

**Residual risk.** One person with many addresses can use up the daily total and block the form for
others until midnight UTC. The email address is not verified, so an enquiry proves nothing about
who sent it; sales staff must treat it as a claim. A CAPTCHA would raise the cost of both and is
not included.
