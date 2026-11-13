# 4. Database Engineering

> **Chapter status.** Written for Phases 2 and 3. The schema, constraints, indexes, sequences,
> view, audit trigger, roles and grants are **Implemented · Tested** (`test_constraints.py`,
> `test_migrations.py`, `test_privileges.py`, `test_seed.py`). Since Phase 3 the *writers* that
> use them are also **Implemented · Tested**: row locking before money moves, transient-error
> retries, single-use approvals by conditional update, the audit hash chain, outbox claiming with
> `SKIP LOCKED` (`test_concurrency.py`, `test_audit_chain.py`, `test_outbox.py`). Appendix C is
> a complete catalog generated from the live schema; this chapter explains it.

**The schema in numbers** (queried from the migrated test database): 29 tables, 107 CHECK
constraints, 65 foreign keys, 30 UNIQUE constraints, 8 partial unique indexes, 7
business-number sequences, 1 view, 1 trigger function with 2 triggers, 2 extensions (`vector`,
`pg_trgm`).

## 4.1 PostgreSQL fundamentals this project relies on

**Transactions and ACID.** A transaction groups statements so they succeed or fail together.
*Atomicity*: all or nothing. *Consistency*: every constraint holds at commit. *Isolation*:
concurrent transactions do not see each other's uncommitted work. *Durability*: once committed,
the change survives a crash (it was written to the write-ahead log, the WAL, first). FlowOps
relies on atomicity for "the business write, its audit row and its outbox event commit together"
and on consistency for every money invariant.

**MVCC.** PostgreSQL uses multi-version concurrency control: an UPDATE writes a *new row version*
and the old one stays visible to transactions that started earlier. Readers never block writers
and writers never block readers. Two writers to the *same row* do conflict: the second waits for
the first to commit or roll back. This is why `SELECT … FOR UPDATE` (take the row lock *now*) is
the planned tool for money rows. A consequence worth knowing: an UPDATE that matches no rows does
nothing at all, not even constraint checking. That was a real test bug (§4.10).

**Isolation levels** and the anomalies they allow:

| Level | Dirty read | Non-repeatable read | Phantom | Serialization anomaly |
|---|:-:|:-:|:-:|:-:|
| Read committed (PostgreSQL default, used here) | no | possible | possible | possible |
| Repeatable read (snapshot) | no | no | no (in PostgreSQL) | possible |
| Serializable (SSI) | no | no | no | no; may abort with `40001` |

FlowOps uses `READ COMMITTED` plus explicit locks and constraints rather than `SERIALIZABLE`
everywhere. Serializable would make every transaction potentially abortable, so every write path
would need retry logic. The few places that need serial behaviour get row locks, and **unique
constraints handle the classic race** ("check that no duplicate exists, then insert"). Under any
isolation level, two transactions can both check, both find nothing and both insert. Only a
unique index makes the second insert fail.

**Constraints** are rules the database enforces on every write, whatever program issued it:

- `NOT NULL`, `PRIMARY KEY` (unique + not null), `FOREIGN KEY` (the referenced row must exist);
- `UNIQUE` (no two rows share the value; **NULLs never collide**, so a nullable unique column
  allows many NULLs);
- `CHECK (expression)`: the expression must not be false for the new row. It can reference only
  that row's columns, not other rows or other tables;
- **partial unique index**: `CREATE UNIQUE INDEX … WHERE condition` enforces uniqueness only
  among rows matching the condition. This is the most important tool in this schema (§4.5).

**Indexes.** A B-tree index (the default) supports equality, range and ordering lookups. A GIN
index stores an inverted list (value → rows) and is used here for full-text vectors and for
trigram similarity. PostgreSQL does **not** index foreign-key columns automatically, so every FK
column in FlowOps is indexed explicitly, either by its own index or as the leading column of a
unique constraint. Without that, joins and the FK checks on parent-row updates scan the child
table.

**Sequences** generate increasing numbers. `nextval` is **not transactional**: a rolled-back
transaction still consumes its number. Gaps in `INV-` numbers are therefore normal and must not be
"fixed".

## 4.2 Schema conventions and why

| Convention | Choice | Reason |
|---|---|---|
| Primary keys | `BIGINT GENERATED ALWAYS AS IDENTITY`; `UUID` for `workflow_runs` and `approval_requests` | Integers are compact and readable. Runs and approvals appear in URLs and are created by clients, so unguessable UUIDs prevent enumeration (`/approvals/1`, `/approvals/2`…). `ALWAYS` forbids application-supplied ids |
| Business numbers | `INV-1001` style: column default `'INV-' \|\| nextval('invoice_number_seq')`, sequences start at 1001 | Humans and requests say "INV-1001", not internal ids. The database assigns them, so they cannot be forgotten or collide under concurrency |
| Money | `NUMERIC(14,2)` + Python `Decimal`; `currency CHECK (currency = 'INR')` on money headers | Exact decimal arithmetic. Up to ₹999,999,999,999.99. Single currency is an explicit MVP limit |
| Enumerations | `VARCHAR(n)` + named `CHECK (col IN (…))`, generated from Python `StrEnum` | Native PostgreSQL `ENUM` values cannot be removed or renamed easily in a migration; a CHECK is replaced in one statement |
| Time | `TIMESTAMPTZ` (UTC); `DATE` for invoice dates | Timezone-naive timestamps cause off-by-hours bugs in "within 30 days" rules |
| Financial records | Never deleted; amounts corrected by new rows (refunds, credit notes, `void`) | The history of money must be reconstructable |
| Optimistic locking | `version` column on mutable workflow entities | Detects lost updates without holding locks across user think-time |
| Constraint names | Naming convention `ck_<table>_<name>`, `uq_…`, `fk_…`, `ix_…`, `pk_…` | Migrations can address constraints; tests assert *which* constraint fired; errors are readable |
| Soft delete | None | Nothing is deleted; entities move to terminal states |
| JSONB | Only for schemaless payloads: policy parameters, step summaries, frozen approval payloads, audit diffs, outcomes | Structured where integrity matters, flexible where it does not |

The helper that turns an enum into a constrained column (`backend/app/database/base.py`):

```python
def enum_column(enum_cls: type[StrEnum], name: str, **kwargs: Any) -> Any:
    return mapped_column(
        SAEnum(enum_cls, native_enum=False, create_constraint=True, name=name,
               length=max(len(m.value) for m in enum_cls),
               values_callable=lambda e: [m.value for m in e],
               validate_strings=True),
        **kwargs)
```

`native_enum=False, create_constraint=True` produces `VARCHAR(n)` plus `CHECK (status IN
('issued', 'partially_paid', 'paid', 'void'))`. `values_callable` stores the enum's *values*, not
its member names, so renaming a Python member never changes stored data. The column length is the
longest value, which mattered in a test bug (§4.10).

## 4.3 The complete entity-relationship diagram

The full schema, relationships only. `users` is omitted for readability: 15 foreign keys point
to it (`created_by`, `owner_id`, `actor_user_id`, `requested_by`, `decided_by_user_id`,
`assigned_to`, `resolved_by`…). Columns are in the three detailed diagrams after this one and in
Appendix C.

```mermaid
erDiagram
  companies ||--o{ contacts : employs
  companies ||--o| customers : "becomes (unique)"
  companies ||--o{ leads : "interested in"
  companies ||--o{ opportunities : ""
  contacts ||--o{ leads : ""
  contacts ||--o{ customers : "billing contact"
  contacts ||--o{ support_tickets : ""
  products ||--o{ leads : ""
  products ||--o{ quote_lines : ""
  products ||--o{ order_lines : ""
  leads ||--o| opportunities : "converts to (unique)"
  opportunities ||--o{ quotes : "revisions"
  quotes ||--o{ quote_lines : contains
  quotes ||--o| orders : "accepted as (unique)"
  customers ||--o{ orders : places
  customers ||--o{ invoices : billed
  customers ||--o{ payments : pays
  customers ||--o{ support_tickets : raises
  orders ||--o{ order_lines : contains
  orders ||--o{ orders : "parent of replacement"
  orders ||--o| invoices : "invoiced once (unique)"
  orders ||--o{ support_tickets : "subject of"
  support_tickets ||--o| orders : "replacement source"
  support_tickets ||--o{ refund_requests : ""
  support_tickets ||--o{ credit_notes : ""
  invoices ||--o{ payment_allocations : "settled by"
  payments ||--o{ payment_allocations : "split into"
  invoices ||--o{ refund_requests : ""
  invoices ||--o{ credit_notes : ""
  refund_requests ||--o| credit_notes : "paired (unique)"
  approval_requests ||--o{ quotes : authorizes
  approval_requests ||--o{ refund_requests : authorizes
  approval_requests ||--o{ credit_notes : authorizes
  workflow_runs ||--o{ workflow_runs : "parent of"
  workflow_runs ||--o{ workflow_steps : ""
  workflow_runs ||--o{ tool_executions : ""
  workflow_runs ||--o{ llm_calls : ""
  workflow_runs ||--o{ approval_requests : "requested by"
  workflow_runs ||--o{ escalations : ""
  workflow_runs ||--o{ audit_logs : ""
  workflow_steps ||--o{ tool_executions : ""
  workflow_steps ||--o{ llm_calls : ""
  tool_executions ||--o{ domain_events : causes
  domain_events ||--o{ workflow_runs : triggers
  tool_executions ||--o{ payment_allocations : ""
  tool_executions ||--o{ audit_logs : ""
  approval_requests ||--o{ tool_executions : "gates"
  tool_executions ||--o| approval_requests : "executed by"
  approval_requests ||--o{ audit_logs : ""
  policy_documents ||--o{ policy_chunks : "split into"
```

*Figure 4.1 — Complete entity-relationship diagram (Implemented · Tested; derived from the 65
foreign keys in the live schema). `business_policies` and `sim_gateway_payouts` have no
relationships to other business tables: policies are looked up by key, and the gateway ledger
deliberately has no foreign keys because it models an external system.*

![Figure 4.2](diagram:02-data-model-01)

*Figure 4.2 — Commercial core: companies → leads → opportunities → quotes → customers → orders,
with columns.*

![Figure 4.3](diagram:02-data-model-02)

*Figure 4.3 — Support and finance: tickets, invoices, payments, allocations, refunds, credit
notes, and the simulated gateway ledger.*

![Figure 4.4](diagram:02-data-model-03)

*Figure 4.4 — Governance and execution: users, policies, policy documents and chunks, approvals,
escalations, workflow runs, steps, tool executions, LLM calls, the outbox, the audit log.*

## 4.4 The important relationships, explained

**Company, customer, lead.** A *company* is any organization we know of. A *customer* is a
company we bill: it has payment terms and can be on credit hold. A company becomes a customer
at most once (`customers.company_id` unique). Leads and opportunities belong to companies, so a
prospect does not need billing data. In the seed world, Tarang Media and Vistara Hospitality are
prospects only.

**Lead → opportunity → quote → order.** A lead converts into at most one opportunity
(`opportunities.lead_id` unique). An opportunity has quote *revisions*
(`unique (opportunity_id, revision)`), at most one of them *live* at a time (§4.5). An accepted
quote becomes at most one order (`orders.quote_id` unique, nullable). Orders that did not come
from a quote (replacements) have `quote_id = NULL`, and NULLs never collide. One plain UNIQUE
therefore expresses "a quote can be accepted only once" without a partial index.

**Order → invoice: exactly once.** `invoices.order_id` is unique. A retried or redelivered
`order.created` event can try to insert a second invoice, and the database refuses. This is
*business-level idempotency* (§4.8).

**Replacement orders** reference their parent order (`parent_order_id`, a self-reference) and
the ticket that caused them (`source_ticket_id`). The ticket in turn references an order: that
is the `orders ↔ support_tickets` reference cycle, closed with `use_alter` (Chapter 3 §3.10).
The CHECK `replacement_shape` requires a replacement to have both references and a total of
exactly zero, so it can never be invoiced. `standard_shape` requires a standard order to have no
parent and a positive total.

**Payments ↔ invoices: many-to-many through allocations.** One payment can settle several
invoices, and one invoice can be paid by several payments. `payment_allocations` is the
immutable link (`unique (payment_id, invoice_id)`), recording which tool execution created it.

**Refunds and credit notes.** A refund request is against an invoice, usually from a ticket. A
processed refund is paired with exactly one credit note (`credit_notes.refund_request_id`
unique). A credit note row exists only once issued; a *proposed* credit note lives in the
approval request's frozen payload.

**Approvals** reference the business object they authorize through `entity_type` + `entity_id`
(a polymorphic reference, so there is no FK on that pair), and the quote, refund or credit note
points back via `approval_request_id`. `tool_executions.approval_request_id` and
`approval_requests.executed_tool_execution_id` form the second reference cycle.

**Execution trace.** A workflow run has steps, tool executions and LLM calls. Tool executions
cause outbox events. An event can trigger a child run (`trigger_event_id`). That closes the third
cycle: `workflow_runs → domain_events → tool_executions → workflow_runs`.

## 4.5 Constraints: the invariants the database enforces

The design principle: **if a state is impossible in the business, make it impossible in the
database.** The service layer will check the same rules first, to produce friendly errors, but
correctness does not depend on it. A bug, a race or an LLM-proposed action that slips past the
code fails at the database.

### Money invariants (finance)

```python
# backend/app/models/finance.py
_OUTSTANDING = "(total_amount - amount_credited - amount_paid + amount_refunded)"
_NET_PAID = "(amount_paid - amount_refunded)"

class Invoice(IdPk, Timestamps, Versioned, Base):
    ...
    __table_args__ = (
        CheckConstraint(INR_ONLY, name="currency_inr"),
        CheckConstraint("total_amount = subtotal + tax_amount", name="total_arithmetic"),
        CheckConstraint("total_amount > 0", name="total_positive"),
        CheckConstraint("amount_paid >= 0 AND amount_refunded >= 0 AND amount_credited >= 0",
                        name="amounts_nonnegative"),
        CheckConstraint("amount_refunded <= amount_paid", name="refunded_le_paid"),
        CheckConstraint(f"{_NET_PAID} + amount_credited <= total_amount",
                        name="settlement_le_total"),
        CheckConstraint("due_date >= issue_date", name="due_after_issue"),
        CheckConstraint(
            f"(status = 'void' AND amount_paid = 0) "
            f"OR (status = 'paid' AND {_OUTSTANDING} = 0) "
            f"OR (status = 'partially_paid' AND {_OUTSTANDING} > 0 AND {_NET_PAID} > 0) "
            f"OR (status = 'issued' AND {_OUTSTANDING} > 0 AND {_NET_PAID} = 0)",
            name="status_matches_amounts"),
        ...
    )
```

The arithmetic, stated once:

$$\text{net\_paid} = \text{amount\_paid} - \text{amount\_refunded}$$
$$\text{outstanding} = \text{total} - \text{amount\_credited} - \text{net\_paid}$$

Each invariant has a reason:

- `refunded_le_paid`: you cannot refund money you never received.
- `settlement_le_total`: net cash plus credits never exceeds what was billed, so outstanding is
  never negative. Over-allocation of a payment is impossible.
- `status_matches_amounts`: the status cannot disagree with the amounts. `paid` means
  **settled** (nothing outstanding, by payment and/or credit), not "paid in cash". If a service
  adds an allocation but forgets to update the status, the commit fails instead of leaving an
  invoice that says "issued" while fully paid, or "paid" with money outstanding.

**Worked example** (seed invoice `INV-1004`): total ₹1,06,200, one payment of ₹50,000. Then
net_paid = 50,000 and outstanding = 1,06,200 − 0 − 50,000 = 56,200 > 0, so the only legal status
is `partially_paid`. Writing `status = 'paid'` with these amounts fails with
`ck_invoices_status_matches_amounts`.

**Why CHECK constraints spell the formula out.** A CHECK can reference only the row's own
columns, not a view or a function of other rows. The formula is therefore repeated as an SQL
expression (generated from one Python constant, so it cannot diverge between constraints).
Readers use the `invoice_balances` view instead of re-implementing it:

```sql
CREATE VIEW invoice_balances AS
SELECT id AS invoice_id, invoice_number, customer_id, status, reconciliation_status,
       due_date, total_amount, amount_paid, amount_refunded, amount_credited,
       amount_paid - amount_refunded AS net_paid,
       total_amount - amount_credited - amount_paid + amount_refunded AS outstanding
FROM invoices
```

The application role can only `SELECT` from it (**Tested**:
`test_invoice_balances_view_is_read_only_for_app`).

**A deliberate denormalization.** `invoices.amount_paid` duplicates the sum of the invoice's
`payment_allocations.amount`. Normalization says derive it. It is stored because a CHECK can
guard a stored column against over-allocation, but cannot guard a sum over another table. The
cost is a consistency obligation: it is updated only in the same transaction as the allocation,
under a row lock (Phase 3), and the benchmark's global invariant checker compares it with the sum
after every scenario (`06` §5).

The same pattern on payments: `allocated_amount` is bounded by `amount`, and
`status_matches_allocation` ties `unmatched`, `partially_allocated` and `allocated` to it.

### Arithmetic invariants (sales)

Quotes: `total = subtotal - discount_amount + tax_amount`, `discount_amount <= subtotal`,
`discount_pct BETWEEN 0 AND 100`, `tax_rate BETWEEN 0 AND 1`. Quote and order lines:
`line_total = quantity * unit_price`. Orders: `total_amount = subtotal + tax_amount`. These do not
compute anything. They reject a row whose numbers do not add up, which catches rounding bugs and
any attempt to write a model-invented total.

### State-shape invariants

A status value often implies that other columns are set:

| Constraint | Rule |
|---|---|
| `ck_orders_delivered_has_timestamp` | `delivered` ⇒ `delivered_at` set (return windows are computed from it) |
| `ck_refund_requests_processed_has_gateway_ref` | `processed` ⇒ `gateway_reference` and `processed_at` set; a refund cannot be "done" without proof from the gateway |
| `ck_support_tickets_resolved_has_resolution` | `resolved`/`closed` ⇒ `resolution_type` and `resolved_at` set |
| `ck_approval_requests_decided_has_decider` | `approved`/`rejected`/`executed` ⇒ decider and decision time set |
| `ck_approval_requests_executed_has_timestamp` | `executed` ⇒ `executed_at` set |
| `ck_approval_requests_not_self_approved` | `decided_by_user_id <> requested_by_user_id`: the **four-eyes rule** in the database. A NULL decider (undecided) passes, as intended, because a CHECK fails only on *false* |
| `ck_workflow_runs_terminal_has_finished_at` | terminal statuses ⇒ `finished_at` set |
| `ck_escalations_resolved_has_resolver` | `resolved` ⇒ resolver and time set |
| `ck_domain_events_processed_has_timestamp` | `processed` ⇒ `processed_at` set |

### Format and range invariants

SHA-256 columns must match `^[0-9a-f]{64}$` (`request_hash`, `args_hash`, `payload_hash`,
`row_hash`, `prev_hash`). Emails and domains must be lowercase (so uniqueness is
case-insensitive in practice). `qualification_score BETWEEN 0 AND 100`. `payment_terms_days IN
(0, 15, 30, 45, 60)`. `request_text` ≤ 4,000 characters and ticket descriptions ≤ 5,000: input
limits enforced at the last layer as well as in the API.

### Partial unique indexes: uniqueness among *live* rows only

| Index | Unique over | Among rows where | Prevents |
|---|---|---|---|
| `uq_leads_open_company_product` | `(company_id, product_id)` | `status IN ('new','qualified')` | Duplicate open leads, even when two requests race |
| `uq_quotes_live_per_opportunity` | `opportunity_id` | `status IN ('draft','pending_approval','approved')` | Two live quotes for one opportunity |
| `uq_orders_replacement_per_ticket` | `source_ticket_id` | `order_type = 'replacement'` | Shipping two replacements for one ticket after a retry |
| `uq_refund_requests_live_per_ticket` | `ticket_id` | `ticket_id IS NOT NULL AND status NOT IN ('rejected','failed')` | Double refunds per ticket; also blocks splitting a refund into two requests on one ticket |
| `uq_tool_executions_succeeded_key` | `idempotency_key` | `status = 'succeeded'` | Executing the same operation twice; failed attempts remain as separate rows |
| `uq_approval_requests_pending_action` | `(action_type, entity_type, entity_id, payload_hash)` | `status = 'pending'` | Duplicate approval requests for one action; retries reuse the pending one |
| `uq_business_policies_active_key` | `policy_key` | `is_active` | Two active versions of one policy |
| `uq_escalations_open_issue` | `(entity_type, entity_id, reason_code)` | `status = 'open'` | Duplicate open escalations for one issue |

**Why partial, and why this beats "check then insert".** A plain unique index on
`(company_id, product_id)` would forbid a new lead after an old one was disqualified or
converted, which is legitimate history. The partial index enforces uniqueness only among open
leads. It also closes the race that application code cannot: two concurrent requests both run
`SELECT … WHERE company_id = 7 AND product_id = 1 AND status IN (…)`, both see nothing, and both
insert. With the index, the second insert waits for the first transaction and then fails with a
unique violation. (This is the third Phase 2 "explain-it" question in `08`.)

## 4.6 Indexes beyond uniqueness

| Index | Type | Why |
|---|---|---|
| Every FK column | B-tree | Joins and FK checks; PostgreSQL does not create these automatically |
| `ix_companies_normalized_name_trgm` | GIN, `gin_trgm_ops` | Fuzzy duplicate detection: `similarity(normalized_name, 'abc tech') > 0.4` finds "abc technologies" quickly (used from Phase 3) |
| `ix_policy_chunks_tsv` | GIN on a `tsvector` | Full-text search over policy prose (Phase 4) |
| `ix_domain_events_claim` | B-tree `(status, available_at)` | The worker's claim query: `WHERE status = 'pending' AND available_at <= now()` |
| `ix_tool_executions_tool_status`, `ix_*_status` | B-tree | Dashboard and benchmark filters by status |
| `ix_audit_logs_entity`, `ix_audit_logs_occurred_at` | B-tree | "History of INV-1004"; time-ordered audit views |
| `ix_payments_customer_received` | B-tree `(customer_id, received_at)` | Duplicate-payment detection within a time window |

**No vector (ANN) index yet, on purpose.** `policy_chunks.embedding` is a `vector(384)` column
with no HNSW or IVFFlat index. A few hundred chunks are searched exactly, which is fast and gives
exact results. An approximate index trades recall for speed and only pays off at much larger
scale (`01` §13).

**Generated column.** `policy_chunks.tsv` is `GENERATED ALWAYS AS (to_tsvector('english', text))
STORED`. PostgreSQL maintains it, so it can never be stale relative to `text`.

## 4.7 Transactions, isolation and locking in practice

**Isolation level.** Every connection runs PostgreSQL's default, READ COMMITTED: each statement
sees the data committed before *that statement* began. Two transactions can therefore both read
`amount_paid = 0` on the same invoice and both decide there is room for their payment. The
techniques below are how FlowOps closes that gap without paying for SERIALIZABLE everywhere.
All are **Implemented · Tested** since Phase 3.

**1. One tool execution = one transaction.** The business write, its `tool_executions` row, its
audit row(s) and any outbox events commit together or not at all (`tools/executor.py`). A crash
in the middle leaves nothing half-written. The one deliberate exception is the payout gateway,
whose external call sits between two commits (Chapter 13 §13.10).

**2. Pessimistic row locks before money moves.** Every service lookup that precedes a money
change takes the row lock with `SELECT … FOR UPDATE`:

```python
# backend/app/services/finance/payments.py
def payment_by_reference(session: Session, reference: str, *, lock: bool = False) -> Payment:
    query = select(Payment).where(Payment.payment_reference == reference)
    payment = session.scalar(
        query.with_for_update().execution_options(populate_existing=True)
        if lock else query)
```

The second transaction blocks at that `SELECT` until the first commits, then reads the *new*
`amount_paid` and refuses the over-allocation with a readable `VALIDATION_ERROR`.

**`populate_existing` is not optional.** PostgreSQL returns the fresh row after the lock is
granted, but SQLAlchemy's identity map already holds a Python object for that primary key and,
by default, keeps the stale attribute values. The lock would then protect nothing: the code
would compute on the old `amount_paid`. Every locking read in FOR UPDATE paths sets
`populate_existing=True`, which overwrites the cached object with the row the database just
returned. This was a real bug found in Phase 3 (DEVLOG, "Locked reads must refresh").

**3. Lock ordering.** A transaction that locks two rows always takes them in the same order:
`allocate_payment` locks the payment, then the invoice (`tools/payment_tools.py:61-62`);
refund settlement locks the refund, then its invoice. Two transactions that took the same pair in
opposite orders could each wait for the other (a deadlock); a fixed order makes that cycle
impossible.

**4. Retries on transient errors.** If PostgreSQL aborts a transaction with SQLSTATE `40001`
(serialization failure) or `40P01` (deadlock detected), the executor rolls back and retries the
whole tool call, at most three times, sleeping a random time between 0 and `0.05 × 2^attempt`
seconds ("full jitter", so racing retries spread out instead of colliding again). The retry
reuses the same operation key, so it cannot create a second record.

```python
# backend/app/tools/executor.py
RETRYABLE_SQLSTATES = {"40001", "40P01"}       # serialization failure, deadlock
MAX_TRANSIENT_RETRIES = 3
...
if sqlstate in RETRYABLE_SQLSTATES and attempt <= MAX_TRANSIENT_RETRIES:
    time.sleep(random.uniform(0, 0.05 * 2 ** attempt))   # full jitter
```

**5. Conditional updates for single-use transitions.** An approval may authorize exactly one
execution. Instead of "read status, check, write", the executor moves it with one statement whose
`WHERE` clause *is* the check:

```python
# backend/app/tools/executor.py  (_consume_approval)
moved = session.execute(
    update(ApprovalRequest)
    .where(ApprovalRequest.id == approval.id,
           ApprovalRequest.status == ApprovalStatus.APPROVED,
           ApprovalRequest.version == approval.version)
    .values(status=ApprovalStatus.EXECUTED, executed_at=self.clock.now(),
            version=ApprovalRequest.version + 1)
    .returning(ApprovalRequest.id)).scalar()
if moved is None:
    raise ConflictError("approval was already used or is no longer approved")
```

Under READ COMMITTED, the second concurrent `UPDATE` waits for the first's row lock, then
re-evaluates its `WHERE` against the committed row, finds `status = 'executed'`, and updates zero
rows. `RETURNING` tells the code which case happened. The `version` column adds optimistic
concurrency: a decision made on an outdated copy also updates nothing.

**6. `FOR UPDATE SKIP LOCKED` in the outbox.** Workers claim due events with

```python
# backend/app/outbox/dispatcher.py
select(DomainEvent)
    .where(DomainEvent.status.in_([EventStatus.PENDING, EventStatus.FAILED]),
           DomainEvent.available_at <= now)
    .order_by(DomainEvent.id).limit(limit).with_for_update(skip_locked=True)
```

`SKIP LOCKED` makes a second worker skip rows the first has locked instead of waiting, so
several workers drain the queue in parallel and no event is claimed twice. Claimed events move to
`processing` and the claim commits immediately; each event is then handled in its own transaction.

**7. One advisory lock for the audit chain.** See §4.9.

**How it is tested.** `test_concurrency.py` runs real threads with separate connections against a
scratch database (created, migrated, seeded and dropped by the module, because these tests must
commit):

| Test | Race | Asserted result |
|---|---|---|
| `test_two_payments_racing_for_one_invoice_cannot_overpay_it` | Two ₹1,000 payments allocated to one ₹1,180 invoice at once | Exactly one `SUCCEEDED`, one `FAILED`/`VALIDATION_ERROR`; `amount_paid = 1000.00`; one allocation row |
| `test_one_approval_cannot_be_executed_twice_concurrently` | Two executions of one approved ₹15,000 refund | Exactly one succeeds; one payout; approval `executed` |

A `threading.Barrier` releases both threads together so the two transactions really overlap.
(Not yet done: a negative control that removes the lock and shows the test failing. That would
prove the test can detect the bug, not only that the code passes it.)

## 4.8 Idempotency at three levels

| Level | Key | Enforced by | Protects against | Status |
|---|---|---|---|---|
| Request | `Idempotency-Key` header + SHA-256 of the canonical body | `unique (actor_user_id, idempotency_key)` on `workflow_runs`; `request_hash` format CHECK | Client retries, double-clicks **Implemented · Tested** (`api/actions.py`; same key + same body replays the first response, same key + different body → `409 IDEMPOTENCY_KEY_REUSED`; `test_api_actions.py`) |
| Operation | `sha256(run_id, plan_step_id, tool_name, canonical_args)` | `uq_tool_executions_succeeded_key` (partial) | A step re-executing a write after a transient error or resume **Implemented · Tested** (`tools/executor.py`; the key is hashed from the *exact* arguments, never the redacted ones; replay runs before the approval gate; `test_executor_refunds.py`) |
| Business | Natural uniqueness | One invoice per order; one live refund per ticket; one replacement per ticket; unique `payment_reference`; one open lead per company + product; one pending approval per action + payload; unique gateway `idempotency_key` | Duplicates created by *different* runs or processes | **Tested** |

The business level matters most. Request and operation keys only work when the retry carries
the same key. Only constraints hold when two *independent* requests race.

## 4.9 Audit logging in the database

`audit_logs` records every business write and every blocked or failed attempt: actor, run, tool
execution, action, entity, redacted changes, policy result and references, approval information,
outcome. Three mechanisms make it append-only:

1. **Privileges**: the application role has only `INSERT` and `SELECT` on `audit_logs`, and no
   `DELETE` anywhere (ADR-0014).
2. **Triggers** block `UPDATE`, `DELETE` and `TRUNCATE` for *every* role, including the owner:

```sql
CREATE FUNCTION audit_logs_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only: % rejected', TG_OP
        USING ERRCODE = 'integrity_constraint_violation';
END
$$;
CREATE TRIGGER audit_logs_no_update_delete BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION audit_logs_reject_mutation();
CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs
    FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_reject_mutation();
```

   `TRUNCATE` needs its own statement-level trigger because it does not fire row triggers.
3. **Hash chain** (**Implemented · Tested**, `audit/chain.py`):
   `row_hash = sha256(canonical(row fields + prev_hash))`. Each row commits to its predecessor,
   so editing or deleting any row breaks every link after it.

```python
# backend/app/audit/chain.py
def append_audit(session: Session, event: AuditEvent, *, clock: Clock) -> AuditLog:
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": AUDIT_CHAIN_LOCK})
    prev_hash = session.scalar(select(AuditLog.row_hash).order_by(AuditLog.id.desc()).limit(1))
    row = AuditLog(..., changes=to_jsonable(redact(event.changes)), prev_hash=prev_hash)
    row.row_hash = compute_row_hash(row)
```

   *Why an advisory lock.* Without it, two transactions could both read the same head and both
   link to it, forking the chain. `pg_advisory_xact_lock(key)` is a lock on an arbitrary number
   rather than on a row; the `_xact_` variant is released automatically at commit or rollback, so
   it can never leak. The cost is that audit inserts serialize, which is acceptable at this
   write volume (and is the first thing to revisit at scale: per-tenant or batched chains).

   *What exactly is hashed.* The stored form, not the in-memory form: changes are redacted, then
   converted to JSON-native values (`Decimal` → string), and `occurred_at` is in UTC at
   microsecond precision, which is what `TIMESTAMPTZ` stores. Otherwise re-reading the row and
   re-hashing would give a different digest (`test_hash_survives_the_database_round_trip`).
   Canonical JSON sorts keys and refuses floats.

   *Verification.* `GET /audit-logs/verify` walks the chain in id order, recomputes every hash and
   reports the first broken id and the reason. `test_audit_chain.py` edits a row and deletes a
   row (as the owner, with the trigger disabled, which is the only way) and checks that both are
   detected. `row_hash` is unique and both hash columns are format-checked.

**Honest limit: tamper evidence, not tamper proofing.** A database superuser can disable the
trigger and rewrite the entire chain consistently. Detecting that requires anchoring periodic
chain heads outside the database (`STRETCH`).

**Tests** (`test_privileges.py`, **Tested**): the application role has no `DELETE`/`TRUNCATE`
on any of the 29 tables; it has only `INSERT`/`SELECT` on `audit_logs`; PostgreSQL refuses its
`DELETE` with a permission error; it cannot `UPDATE` audit rows; the trigger blocks `UPDATE`,
`DELETE` and `TRUNCATE` even for the owner (parametrized); and the application role cannot
`setval` sequences, so it cannot rewind business numbers.

## 4.10 Data consistency, and how the constraints are tested

**Every constraint has a test that tries to violate it** (Phase 2 exit criterion):

- `test_check_constraint_rejects_violation` is parametrized over **69 non-enum CHECK
  constraints**. Each case builds a valid row with a factory, breaks exactly one rule, and
  asserts the rejection came from *that* constraint by name:

```python
@contextmanager
def violates(session: Session, constraint: str) -> Iterator[None]:
    with pytest.raises(IntegrityError) as caught, session.begin_nested():
        yield
        session.flush()
    actual = caught.value.orig.diag.constraint_name
    assert actual == constraint, f"rejected by {actual!r}, expected {constraint!r}"
```

- The **38 enum CHECK constraints** are verified by comparing each constraint's definition in
  `pg_constraint` with its Python enum's values, plus three raw-SQL violation samples.
- Each of the 8 partial unique indexes has its own test.
- `test_every_check_and_partial_unique_has_a_case` **fails if a new constraint appears without a
  test case**, so coverage cannot quietly erode.

Four test bugs from the DEVLOG are worth knowing, because each is a general lesson:

1. **A test that cannot fail proves nothing.** An enum test ran `UPDATE refund_requests SET status
   = …` on a table with zero rows. An UPDATE that matches nothing evaluates no CHECK, so the test
   "passed". The fix inserts a row first and asserts the table is non-empty.
2. **The wrong error can hide the right one.** The value `'not_a_real_value'` (16 characters) was
   rejected for *length* by a `varchar(15)` column before the CHECK ran. A short value reaches the
   CHECK. Asserting the constraint name catches this whole class of mistake.
3. **Guessed thresholds.** `assert len(columns) >= 40` failed with 38. Before lowering it, the
   extra `IN (…)` CHECK was identified: `ck_customers_payment_terms_set`, an integer whitelist,
   correctly not an enum.
4. **Sequences are not transactional.** Rolled-back tests still consume numbers, so seed tests
   re-run the loader (which realigns sequences) before asserting "next invoice is `INV-1009`".

## 4.11 Seeding the base world

`backend/app/seed/loader.py` loads the 14 default policies (`config/policies.yaml`) and the
synthetic world (`benchmark/datasets/fixtures/base_world_v1.yaml`): 11 users across all roles
(one deliberately inactive), 6 products, 8 companies, 9 contacts, 6 customers (one on credit
hold), 2 leads, 1 opportunity, 1 quote, 8 orders, 8 invoices covering each scenario role (paid,
unpaid, partial, overdue, outside the return window), 6 payments (one unmatched), 2 tickets.

**Idempotency rule:** every record is looked up by its natural key (email, SKU, domain, business
number, payment reference). If it exists, it is left untouched. If not, it is inserted. A second
run creates nothing (**Tested**: `test_second_run_changes_nothing`; also `make seed` on the dev
database prints "nothing to do"). Existing rows are never modified, so editing the fixture cannot
silently rewrite a database that has since diverged.

**Sequence realignment.** Seed rows carry explicit numbers (`INV-1008`). Without correction the
next generated number would collide with them:

```python
def advance_sequences(session: Session) -> None:
    for sequence, (table, column) in NUMBER_SEQUENCES.items():
        session.execute(text(
            f"SELECT setval('{sequence}', GREATEST(1000, COALESCE("
            f"(SELECT max(split_part({column}, '-', 2)::bigint) FROM {table}), 1000)))"))
```

`setval(seq, n)` makes the next `nextval` return `n + 1`, so after seeding the next invoice is
`INV-1009` and unseeded sequences still start at 1001 (**Tested**). This is why the loader runs
as the **owner**: the application role may not call `setval`.

**Derived values are computed, not copied**: company `normalized_name` comes from
`core.text.normalize_company_name`, and invoices copy their order's amounts. The database CHECKs
re-verify all the fixture arithmetic on load (`test_derived_values_are_computed_not_copied`).

## 4.12 Migrations and the database roles

Migrations are covered in Chapter 3 §3.10. The role setup they depend on:

| Role | Kind | Privileges | Used by |
|---|---|---|---|
| `flowops` (owner) | LOGIN, bootstrap superuser of the local cluster | Owns the databases and schema | `alembic upgrade`, seed loader, `scripts/db.sh` |
| `flowops_app_role` | NOLOGIN group role | `SELECT, INSERT, UPDATE` on all tables; minus `UPDATE` on `audit_logs`; `SELECT` only on `invoice_balances`; `USAGE, SELECT` on sequences | (granted by the migration) |
| `flowops_app` | LOGIN, member of `flowops_app_role`, `NOSUPERUSER NOCREATEDB NOCREATEROLE` | Inherits the group's privileges | The API, tests by default |

Cluster roles are created by `scripts/db.sh roles`, not by migrations, because roles belong to
the cluster rather than to a database. The migration then `GRANT`s to the group role and sets
`ALTER DEFAULT PRIVILEGES`, so tables created by future migrations get the same grants
automatically. The app password is passed to `psql` as a variable (`:'app_pw'`), so it never
appears in the process list or the server log. TCP connections require scram-sha-256 passwords
from `.env`.

**Why it was added (ADR-0014).** The first setup connected the application as the superuser,
which could disable the audit trigger or delete invoices. With two roles, "financial records are
never deleted" and "audit is append-only" are properties PostgreSQL enforces, not conventions
the code has to remember. A bug, or an attacker holding the application's credentials, cannot
delete an invoice.

## 4.13 Relational versus document storage

The domain is a web of references with integrity requirements: an invoice must point to a real
order, a refund cannot exceed money received, an approval cannot be decided by its requester.
Foreign keys, CHECKs, partial unique indexes and multi-row transactions let **the database
itself** reject invalid states, independently of application bugs or LLM mistakes. A document
database would move all of those guarantees into application code. Document-style storage is
used where it fits, as JSONB columns for schemaless payloads. A separate document store would
add a second consistency boundary for no benefit (ADR-0002).

## 4.14 Common mistakes, failure scenarios and debugging

| Mistake / failure | Consequence | In FlowOps |
|---|---|---|
| Money as `float` / `DOUBLE PRECISION` | Paise drift; "outstanding == 0" never true | `NUMERIC(14,2)` + `Decimal`; `money()` rejects floats |
| "Check then insert" for uniqueness | Duplicates under concurrency | Partial unique indexes |
| Unindexed FKs | Slow joins and slow parent updates | Every FK indexed |
| Status not tied to amounts | "Paid" invoices with money owed | `status_matches_amounts` |
| App connects as superuser | A bug can delete history | Two roles; no DELETE privilege |
| Native ENUM types | Painful migrations | VARCHAR + named CHECK |
| Trusting autogenerate | Missing cycle FKs, missing imports | Reviewed migration; drift test |
| "Fixing" gaps in invoice numbers | Pointless, and dangerous if numbers are reused | Gaps are expected; sequences are not transactional |
| `FOR UPDATE` without refreshing the ORM object | Lock taken, stale values used anyway | `populate_existing=True` on every locking read |
| "Read status, then update" for single-use rows | Two executions both see `approved` | Conditional `UPDATE … WHERE status='approved' RETURNING` |
| Mixing the database clock and the application clock | Rows "not due yet" or "never stale" | Executor writes times from the injected clock; the payout reconciler compares `updated_at` only with `now()` |
| Concurrency tests inside a rolled-back test transaction | Threads cannot see each other's rows; or committed rows leak into other tests | Scratch database per module (`test_concurrency.py`) |

**Debugging an `IntegrityError`.** Read `exc.orig.diag.constraint_name` (or the message). The
naming convention tells you the table and rule, e.g. `ck_payments_status_matches_allocation`.
Look the rule up in Appendix C, then compare the row you tried to write with it. `psql`
commands: `\d+ invoices` (columns, constraints, indexes), `\dp audit_logs` (privileges),
`SELECT * FROM invoice_balances WHERE invoice_number = 'INV-1004'`.

## 4.15 Interview questions for this chapter

1. *Why does a partial unique index prevent duplicate leads under concurrency when application
   code cannot?* Both transactions can pass the "does an open lead exist?" check before either
   commits. The index is checked at insert time against committed and in-progress entries, so the
   second insert blocks on the first and then fails with a unique violation. Partiality allows
   history (old disqualified leads) while forbidding two *open* ones.
2. *What does `NUMERIC(14,2)` protect against that `float` does not?* Binary floating point
   cannot represent most decimal fractions exactly (0.1 + 0.2 ≠ 0.3), so sums drift and equality
   checks on money fail. NUMERIC is exact decimal with fixed scale. Follow-up: *where do you
   round?* Explicitly, half-up to paise, at line totals, tax and discounts (ADR-0011).
3. *Why create `orders.source_ticket_id` with `use_alter`?* It closes a cycle with
   `support_tickets.order_id`. Neither table can be created first with its FK inline, so both
   tables are created and the FK is added afterwards with `ALTER TABLE`. Autogenerate left it
   inline anyway, which would have dropped it silently, and the review caught that.
4. *Your invoice CHECK says `paid` means outstanding is zero. What about a credit note covering
   the whole amount?* Then outstanding is zero with no cash, and the status is `paid`, meaning
   *settled*. That is a deliberate definition, written down in `02` and `03`.
5. *Why store `amount_paid` when it is derivable from allocations?* So a CHECK can prevent
   over-allocation. A CHECK cannot sum another table. The cost is keeping it in sync: same
   transaction, row lock, and an invariant check after every benchmark scenario.
6. *How is the audit log protected, and what is the residual risk?* Privileges (insert/select
   only for the app), triggers blocking update/delete/truncate even for the owner, and a hash chain
   for tamper evidence. A superuser can still rewrite everything consistently, so external
   anchoring is the next step.
7. *Why READ COMMITTED and not SERIALIZABLE?* Serializable would make every transaction
   potentially abortable and force retry logic everywhere. Most of the races here are uniqueness
   races, which indexes solve under any level, plus a few money paths that get explicit row locks.
8. *A colleague wants to delete a wrongly created invoice. What do you say?* Financial records are
   not deleted. The correction is a void status (if nothing was paid) or a credit note. The
   application role cannot `DELETE` anyway, which is the point.
9. *Debugging: inserts into `invoices` fail with `ck_invoices_status_matches_amounts` after you
   added a partial payment.* The code updated `amount_paid` but not `status`. With outstanding > 0
   and net_paid > 0 the only legal status is `partially_paid`. The constraint caught a real bug
   before it reached the data.
10. *Why UUIDs for runs and approvals but integers elsewhere?* Runs and approvals appear in URLs
    and are created through the API, so sequential ids would let anyone enumerate them. Internal
    business rows are referenced by their human business numbers anyway, and integer keys are
    smaller and faster to join.
11. *You added `SELECT … FOR UPDATE` but the race test still double-allocates. Why might that be
    with an ORM?* The identity map kept the stale object, so the code computed on old values
    even though the lock was held. Refresh on lock (`populate_existing`), or re-query the column.
12. *How do you make an approval single-use without SERIALIZABLE?* A conditional update:
    `UPDATE … SET status='executed' WHERE id=:id AND status='approved' RETURNING id`. The second
    writer waits for the row lock, re-checks the `WHERE` on the committed row and updates zero
    rows. Zero rows means "someone else used it": abort.
13. *Why `SKIP LOCKED` for the outbox, and what does it not give you?* Parallel workers claim
    disjoint events without waiting on each other. It does not give ordering across workers or
    exactly-once execution: an event can still be delivered twice after a crash, so every
    handler must be idempotent (FlowOps relies on business-level uniqueness, e.g. one invoice
    per order).
14. *Why does the audit chain need an advisory lock rather than a row lock?* The thing to protect
    is "the current head", which is not a row anyone can lock before inserting the next one. An
    advisory lock on a fixed key serializes appenders; the transaction-scoped form releases
    itself at commit or rollback.
15. *Which errors do you retry, and why only those?* `40001` and `40P01`: the database aborted the
    transaction for concurrency reasons and the same work may succeed if repeated. Constraint
    violations or validation errors are not retried; they would fail the same way again.
