# 03 — Workflow and Entity State Machines

**Status:** `IMPLEMENTED` (Phases 2–5): transition tables in `services/*/states.py` and the Config C
graph in `workflows/config_c/graph.py`, with CHECK constraints and tests (`test_state_machines.py`,
`test_config_c.py`, which checks every conditional edge).

State is explicit everywhere in FlowOps AI. Every mutable business entity has a `status`
column, and allowed values are enforced by a CHECK constraint. Allowed *transitions* are enforced in
code by a single transition table per entity (`services/<domain>/states.py`):

```python
REFUND_TRANSITIONS: dict[RefundStatus, frozenset[RefundStatus]] = {
    RefundStatus.REQUESTED:        frozenset({RefundStatus.PENDING_APPROVAL, RefundStatus.APPROVED, RefundStatus.REJECTED}),
    RefundStatus.PENDING_APPROVAL: frozenset({RefundStatus.APPROVED, RefundStatus.REJECTED}),
    RefundStatus.APPROVED:         frozenset({RefundStatus.PROCESSING}),
    RefundStatus.PROCESSING:       frozenset({RefundStatus.PROCESSED, RefundStatus.FAILED}),
    # terminal states map to frozenset()
}

def transition(entity, new_status) -> None:
    if new_status not in TRANSITIONS[entity.status]:
        raise InvalidStateTransition(entity, entity.status, new_status)
    entity.status = new_status   # version column bumps; concurrent writer gets StaleDataError
```

A CHECK constraint can only validate the *value*, not the *move*: it cannot tell
`processed → requested` apart from a legitimate write. Encoding transitions in one table makes them
testable exhaustively: a parametrized test walks every (from, to) pair.

---

## 1. Workflow run status

```mermaid
stateDiagram-v2
  [*] --> received
  received --> running : input valid
  received --> rejected : input invalid or over limits
  running --> awaiting_approval : approval-gated action blocked
  awaiting_approval --> running : decision recorded, run resumed
  awaiting_approval --> cancelled : approval expired or cancelled
  running --> completed : verified outcome
  running --> needs_clarification : missing or ambiguous information
  running --> escalated : handed to a human queue
  running --> rejected : policy denied or approval rejected
  running --> failed : unrecoverable error or verification failed
  completed --> [*]
  needs_clarification --> [*]
  escalated --> [*]
  rejected --> [*]
  failed --> [*]
  cancelled --> [*]
```

*Figure 3.1 — Run lifecycle. `awaiting_approval` is the only non-terminal resting state.
`needs_clarification` is terminal for the run; the user answers by submitting a new request
(linked through `parent_run_id`). Multi-turn conversation state is deliberately out of MVP scope.*

| Terminal status | Meaning | Business writes possible? |
|---|---|---|
| `completed` | All planned actions executed **and verified** | Yes |
| `needs_clarification` | System asked a question instead of guessing | No new writes after the question |
| `escalated` | An `escalations` row exists; a human owns the decision | Possibly earlier, verified writes (e.g. ticket created) |
| `rejected` | Policy denied the action, or a human rejected the approval | Only the records documenting the rejection |
| `failed` | Error or verification failure; an escalation is also opened | Earlier verified steps remain; see §4 on compensation |
| `cancelled` | Approval expired or was cancelled | Same as above |

## 2. Config C orchestration graph

```mermaid
flowchart TD
  S(["start"]) --> V["validate_input"]
  V -- "invalid" --> RJ["reject"]
  V -- "ok" --> U["understand (LLM, validated)"]
  U -- "LLM failed after retry and repair" --> FB["rule-parser fallback"]
  FB -- "parsed" --> RC
  FB -- "unparseable" --> ES["escalate"]
  U -- "out of scope or too ambiguous" --> CL["clarify"]
  U -- "ok" --> RC["resolve_context (DB reads + retrieval)"]
  RC -- "required record missing" --> CL
  RC -- "several candidates" --> DS["disambiguate (LLM picks from listed candidates)"]
  DS -- "picked" --> P
  DS -- "still ambiguous" --> ES
  RC -- "unique" --> P["plan (playbook: eligible actions; LLM chooses only if 2+ eligible)"]
  P -- "nothing eligible" --> ES
  P --> CP["check_policy"]
  CP -- "denied, replans < 1" --> P
  CP -- "denied, no replans left" --> RJ
  CP -- "allowed" --> EX["execute (ToolExecutor, per planned action)"]
  CP -- "approval required" --> EX
  EX -- "blocked: approval required" --> AW["await_approval (interrupt + checkpoint)"]
  AW -- "approved" --> EX
  AW -- "rejected" --> RJ
  AW -- "expired" --> CX["cancel"]
  EX -- "transient failure, attempts < 3" --> EX
  EX -- "permanent failure or retries exhausted" --> ES
  EX -- "all actions done" --> VF["verify (independent read-back)"]
  VF -- "mismatch" --> FL["fail + escalate"]
  VF -- "ok" --> FN["finalize (template + optional LLM explanation, fact-checked)"]
  FN --> E(["end: completed"])
  CL --> E2(["end: needs_clarification"])
  ES --> E3(["end: escalated"])
  RJ --> E4(["end: rejected"])
  FL --> E5(["end: failed"])
  CX --> E6(["end: cancelled"])
```

*Figure 3.2 — Config C graph. Two bounded cycles exist: `check_policy → plan` (at most one
replan) and `execute → execute` (at most 3 attempts for transient errors). LangGraph's
`recursion_limit` (set to 25) is a final backstop against runaway loops.*

### 2.1 Graph state

```python
class RunState(TypedDict):
    run_id: str
    actor: ActorRef                       # user id + role; permissions are re-read from DB
    request: RequestEnvelope              # text + untrusted attachments, with trust labels
    understanding: Understanding | None   # validated LLM (or rule-parser) output
    context: ResolvedContext | None       # records, policies, retrieved chunks (ids + facts)
    plan: list[PlannedAction]             # ordered, each with plan_step_id and args
    replans: int
    executions: Annotated[list[ExecutionRecord], operator.add]   # reducer: append-only
    pending_approval_id: str | None
    verification: VerificationReport | None
    outcome: Outcome | None
    errors: Annotated[list[RunError], operator.add]
```

The `Annotated[..., operator.add]` reducers make `executions` and `errors` append-only across
node updates. A node returns only *new* entries, and LangGraph merges them. This prevents one
node from accidentally overwriting another's history.

### 2.2 Node contracts

| Node | Reads | Writes to state | Side effects | Failure behaviour |
|---|---|---|---|---|
| `validate_input` | request, actor | — | `workflow_steps` row | Over-length, empty, inactive actor → `reject` |
| `understand` | request | `understanding` | `llm_calls` rows | Timeout: 2 retries with backoff. Invalid JSON/schema: 1 repair. Then rule-parser fallback. Then escalate `llm_output_invalid`/`llm_unavailable`. |
| `resolve_context` | understanding | `context` | read-only queries, retrieval | Missing required entity → `clarify`; DB error → retry ×3 then escalate |
| `disambiguate` | context.candidates | `context` | `llm_calls` | Choice not in candidate list → treated as invalid output → escalate `ambiguous_match` |
| `plan` | understanding, context | `plan` | (LLM call only for option choice) | No eligible action → escalate with the eligibility facts |
| `check_policy` | plan, context | per-action decision | — | Denied: one replan with the denied option removed, then `reject` |
| `execute` | plan | `executions`, `pending_approval_id` | business writes via ToolExecutor | Blocked by approval → interrupt. Transient → retry same idempotency key. Permanent → escalate. |
| `await_approval` | pending_approval_id | — | LangGraph `interrupt()`; run `awaiting_approval` | On resume, the decision is **re-read from the DB**; the resume payload is ignored for authority |
| `verify` | plan, executions | `verification` | read-only queries | Any postcondition false → `failed` + escalation `verification_failed` |
| `finalize` | everything | `outcome` | run row updated; optional `llm_calls` | Explanation LLM failure → template explanation (never blocks completion) |

### 2.3 Why this is a graph and not a single LLM loop

The order of operations is known in advance; what varies is *which branch* is taken. A graph
states those branches explicitly. Each edge can be tested on its own, and an approval pause is
a first-class state with a checkpoint, not an LLM "deciding to wait". The model contributes
inside nodes (`understand`, `disambiguate`, the choice in `plan`, `finalize`). It does not decide
what the next node is.

## 3. Entity state machines

### 3.1 Lead

```mermaid
stateDiagram-v2
  [*] --> new : create_lead (after dedup)
  new --> qualified : score >= sales.lead_min_qualification_score
  new --> disqualified : score below minimum or invalid
  qualified --> converted : create_opportunity
  qualified --> disqualified : manual disqualification
  converted --> [*]
  disqualified --> [*]
```

Dedup before `create_lead` refuses (`DUPLICATE_RECORD`) when the same company and product
already has an open lead (`new`/`qualified`, also enforced by `uq_leads_open_company_product`)
**or** a `converted` lead whose opportunity is still open (`prospecting`/`quoted`): a
resubmitted lead for a deal in progress must not open a second lead and opportunity. After that
opportunity is `won` or `lost`, a new lead is allowed (added 2026-11-19 for dev scenario CRS-008,
owner decision D7).

Qualification score (deterministic, 0–100): company resolved (20), contact identified (20),
product identified (20), quantity stated (20), budget stated and ≥ 70% of list value
(20). The weights are configuration, and they are deliberately simple and explainable.

### 3.1a Website enquiry (Phase 14)

```mermaid
stateDiagram-v2
  [*] --> received : record_enquiry (public form)
  [*] --> quarantined : record_enquiry, hidden field filled in
  received --> quote_drafted : prepare_enquiry (worker, system)
  received --> needs_review : prepare_enquiry holds it
  needs_review --> quote_drafted : decide_enquiry (person)
  needs_review --> closed : decide_enquiry (person)
  quarantined --> quote_drafted : decide_enquiry (person)
  quarantined --> needs_review : decide_enquiry, still unclear
  quarantined --> closed : decide_enquiry (person)
  quote_drafted --> closed : decide_enquiry (person)
  closed --> [*]
```

The system can only draft or hold. It holds, with a reason and a case in the sales queue, whenever
the company is not certain: an existing name from a sender not known there, a look-alike name, a
contact of another company, an unreadable name, an open lead or deal for the same product, an
inactive product, or a score below the minimum. It never disqualifies.

### 3.2 Opportunity and Quote

```mermaid
stateDiagram-v2
  state Opportunity {
    [*] --> prospecting
    prospecting --> quoted : first quote created
    quoted --> won : quote accepted
    quoted --> lost : marked lost
    prospecting --> lost
  }
```

```mermaid
stateDiagram-v2
  [*] --> draft : create_quote
  draft --> approved : issue_quote, discount within auto-approve limit
  draft --> pending_approval : issue_quote blocked, approval requested
  pending_approval --> approved : issue_quote re-run after sales_manager approval
  pending_approval --> rejected : sales_manager rejects
  approved --> accepted : accept_quote (creates order atomically)
  approved --> expired : past valid_until
  draft --> superseded : new revision
  approved --> superseded : new revision
  accepted --> [*]
  rejected --> [*]
  expired --> [*]
  superseded --> [*]
```

*A discount above `sales.quote_discount_hard_cap_pct` is denied before a quote row is written;
there is no state for it.*

### 3.3 Order

```mermaid
stateDiagram-v2
  [*] --> created : accept_quote or create_replacement_order
  created --> shipped : simulated logistics
  shipped --> delivered : simulated logistics, sets delivered_at
  created --> cancelled : cancellation or compensation
  delivered --> [*]
  cancelled --> [*]
```

### 3.4 Support ticket

```mermaid
stateDiagram-v2
  [*] --> open : create_ticket
  open --> in_progress : classified and context resolved
  in_progress --> pending_approval : remedy needs approval
  pending_approval --> in_progress : approval rejected
  pending_approval --> resolved : approved remedy executed and verified
  in_progress --> resolved : remedy executed and verified
  open --> escalated
  in_progress --> escalated
  pending_approval --> escalated : approval expired
  resolved --> closed : closure after confirmation period
  escalated --> in_progress : human takes over and resumes
  closed --> [*]
```

### 3.5 Invoice: two independent dimensions

Payment status and reconciliation status are separate on purpose: an invoice can be `paid`
but `needs_review` (e.g. settled by a payment later flagged as a suspected duplicate).

```mermaid
stateDiagram-v2
  state "Payment status" as PS {
    [*] --> issued : generate_invoice
    issued --> partially_paid : allocation, outstanding > 0
    issued --> paid : allocation or credit, outstanding = 0
    partially_paid --> paid : allocation or credit, outstanding = 0
    issued --> void : voided (only if nothing paid)
  }
```

```mermaid
stateDiagram-v2
  state "Reconciliation status" as RS {
    [*] --> unreconciled
    unreconciled --> reconciled : allocations equal amount_paid and payments unambiguous
    unreconciled --> needs_review : ambiguous match or suspected duplicate
    needs_review --> reconciled : human resolves
    reconciled --> needs_review : new conflicting evidence
  }
```

`paid`/`partially_paid` is computed from amounts after every allocation, credit or refund,
inside the same transaction. It is never set directly. `paid` means **settled**: outstanding is
zero, whether by payment, credit note, or both. The database CHECK
`ck_invoices_status_matches_amounts` (`02-data-model.md` §3.4) rejects any row whose status
disagrees with its amounts, so a service bug cannot persist an inconsistent invoice.

### 3.6 Payment

```mermaid
stateDiagram-v2
  [*] --> unmatched : record_payment
  unmatched --> partially_allocated : allocate part
  unmatched --> allocated : allocate all
  partially_allocated --> allocated : allocate remainder
  unmatched --> flagged_duplicate : suspected duplicate
  unmatched --> needs_review : ambiguous match
  needs_review --> partially_allocated : human allocates
  needs_review --> allocated : human allocates
  flagged_duplicate --> needs_review : human reviews
```

### 3.7 Refund request

```mermaid
stateDiagram-v2
  [*] --> requested : request_refund
  requested --> approved : within auto-approve limit
  requested --> pending_approval : above limit
  requested --> rejected : policy denied
  pending_approval --> approved : finance_manager approves
  pending_approval --> rejected : finance_manager rejects or expiry
  approved --> processing : before gateway call (committed)
  processing --> processed : gateway confirmed (same idempotency key on retry)
  processing --> failed : gateway definitively failed
  processed --> [*]
  rejected --> [*]
  failed --> [*]
```

*`processing` is the explicit "we may have paid" state. A refund is never reported as issued
until it reaches `processed` with a gateway reference.*

### 3.8 Approval request

```mermaid
stateDiagram-v2
  [*] --> pending : executor blocks an action
  pending --> approved : authorized human, not the requester, before expiry
  pending --> rejected : authorized human
  pending --> expired : expires_at passed
  pending --> cancelled : underlying entity no longer valid
  approved --> executed : action executed with matching payload hash (same txn)
  approved --> expired : not executed before expiry
  executed --> [*]
  rejected --> [*]
  expired --> [*]
  cancelled --> [*]
```

### 3.9 Domain event (outbox)

```mermaid
stateDiagram-v2
  [*] --> pending : written in the business transaction
  pending --> processing : claimed with FOR UPDATE SKIP LOCKED
  processing --> processed : handler succeeded
  processing --> failed : handler error, attempts < 5
  failed --> processing : retry after backoff (available_at)
  failed --> dead : attempts = 5, escalation opened
  processed --> [*]
  dead --> [*]
```

## 4. Multi-step consistency and compensation

A run's steps commit separately, so after a failure the system must leave a state that is
**consistent and explainable**, not necessarily "as if nothing happened". Strategy per case:

| Situation | Strategy | Rationale |
|---|---|---|
| Step N fails transiently | Retry step N with its operation idempotency key | Earlier steps are already correct; re-running them is wasted work and risky |
| Order created, invoice generation keeps failing (event dead-lettered) | Order stays; escalation `event_dead_lettered`; order visible as "uninvoiced" | Cancelling a valid order to "undo" would destroy a correct business fact |
| Order created, customer found to be on credit hold before invoicing | **Compensate:** cancel order (`created → cancelled`, its own audited tool call) + escalation | The order should not have existed; cancellation is the business-level inverse |
| Replacement order created, ticket resolution fails verification | **Compensate:** cancel replacement order; ticket → escalated | Prevents shipping a replacement nobody tracks |
| Refund processed by gateway, paired credit note fails | **No automatic compensation** (money already moved); refund stays `processing` → reconciler completes, or escalation `verification_failed` | Some effects cannot be undone by software; the correct response is detection and human review |
| Approval rejected after earlier steps (e.g. refund request created) | Refund → `rejected`; ticket back to `in_progress` | The earlier record documents the decision; nothing to undo |

Compensating actions are ordinary tools (`cancel_order`, …), executed through the same
executor with their own audit rows. A compensation is a *new* fact, never a deletion.
