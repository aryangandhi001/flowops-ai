# 02 — Shared Data Model

**Status:** `IMPLEMENTED` (Phase 2: SQLAlchemy models + Alembic migrations 0001–0002; every CHECK
and partial unique index has a violation test). Any change here must be reflected in a migration and recorded in `docs/DEVLOG.md`.

## 1. Conventions (and why)

| Convention | Choice | Reason |
|---|---|---|
| Primary keys | `BIGINT GENERATED ALWAYS AS IDENTITY` for business tables; `UUID` for `workflow_runs` and `approval_requests` | Integers are compact, fast to join and readable while learning. Runs and approvals appear in URLs and are created by API clients, so unguessable UUIDs avoid enumeration (`/approvals/1`, `/approvals/2`…). |
| Business identifiers | Separate unique human-readable numbers: `INV-1123`, `ORD-1045`, `TCK-1210`. Each is a column default `'<PREFIX>-' \|\| nextval('<entity>_number_seq')`; sequences start at 1001, no zero padding (prefixes `CUST QT ORD INV TCK RF CN`). The seed loader advances each sequence past the highest seeded number | Users and requests refer to "INV-1001", not internal ids. Keeping both lets internal keys stay stable if numbering formats change. |
| Money | `NUMERIC(14,2)`, Python `Decimal`, single currency **INR**. Money-bearing headers (`quotes`, `orders`, `invoices`, `payments`, `credit_notes`, `refund_requests`) carry a `currency` column with `CHECK (currency = 'INR')` | Binary floats cannot represent 0.10 exactly; rounding errors in money are bugs. Multi-currency is out of MVP scope (limitation, documented). |
| Enumerations | `VARCHAR` + `CHECK (col IN (…))`, generated from Python `Enum` | Native PostgreSQL enums are hard to change in migrations (values cannot be removed or renamed easily). CHECK constraints give the same integrity with simpler migrations. |
| Time | `TIMESTAMPTZ` stored in UTC; an injectable clock in code | Timezone-naive timestamps cause off-by-hours bugs; an injectable clock makes "30-day return window" tests deterministic. |
| Financial records | Never updated in place for amounts, never deleted; corrections are new rows (credit notes, refunds, void status) | Auditability: the history of money must be reconstructable. |
| Optimistic locking | `version INTEGER` (SQLAlchemy `version_id_col`) on mutable workflow entities | Detects lost updates between concurrent edits without holding locks across user think-time. |
| Foreign-key indexes | Every FK column is indexed explicitly | PostgreSQL does **not** index FK columns automatically; unindexed FKs make joins and cascaded checks slow. |
| Soft delete | None | Nothing in this domain is deleted; entities move to terminal states. |
| Database roles | Owner role (`flowops`) owns the schema and runs migrations and the seed loader. The application connects as `flowops_app`, a member of the NOLOGIN group `flowops_app_role`, which gets `SELECT, INSERT, UPDATE` on tables, **no `DELETE` on any table**, only `INSERT, SELECT` on `audit_logs`, `SELECT` on the `invoice_balances` view, and `USAGE, SELECT` on sequences (no `setval`) (ADR-0014) | "Financial records are never deleted" and "audit is append-only" become properties PostgreSQL enforces, not conventions application code must remember. A bug or a compromised process holding the app credentials cannot delete invoices or rewrite audit rows. |

Extensions: `pgvector` (embeddings), `pg_trgm` (fuzzy name matching for deduplication).

## 2. Entity-relationship diagrams

The model has 29 tables. It is split into three diagrams for readability. Shared entities
(`customers`, `orders`, `users`) appear in more than one.

### 2.1 Commercial core (Sales → Orders)

```mermaid
erDiagram
  companies ||--o{ contacts : employs
  companies ||--o{ leads : "subject of"
  companies ||--o| customers : "becomes"
  contacts |o--o{ leads : "point of contact"
  products ||--o{ leads : "interest in"
  leads ||--o| opportunities : "converts to"
  opportunities ||--o{ quotes : "priced by"
  quotes ||--|{ quote_lines : contains
  products ||--o{ quote_lines : "priced as"
  quotes |o--o| orders : "accepted as"
  customers ||--o{ orders : places
  orders ||--|{ order_lines : contains
  products ||--o{ order_lines : "ordered as"
  orders |o--o{ orders : "replaced by"
  users ||--o{ leads : creates
  users ||--o{ opportunities : owns

  companies {
    bigint id PK
    varchar name
    varchar normalized_name UK
    varchar domain UK "nullable, lowercase"
  }
  contacts {
    bigint id PK
    bigint company_id FK
    varchar email UK "lowercase"
  }
  products {
    bigint id PK
    varchar sku UK
    numeric unit_price "> 0"
  }
  leads {
    bigint id PK
    bigint company_id FK
    bigint product_id FK
    varchar status "new|qualified|disqualified|converted"
  }
  opportunities {
    bigint id PK
    bigint lead_id FK,UK
    varchar stage "prospecting|quoted|won|lost"
  }
  quotes {
    bigint id PK
    varchar quote_number UK
    bigint opportunity_id FK
    numeric total "= subtotal - discount + tax"
    varchar status
  }
  quote_lines {
    bigint id PK
    bigint quote_id FK
    bigint product_id FK
  }
  customers {
    bigint id PK
    bigint company_id FK,UK
    varchar customer_number UK
    boolean credit_hold
  }
  orders {
    bigint id PK
    varchar order_number UK
    bigint customer_id FK
    bigint quote_id FK "unique when not null"
    varchar order_type "standard|replacement"
    bigint parent_order_id FK
    bigint source_ticket_id FK
  }
  order_lines {
    bigint id PK
    bigint order_id FK
    bigint product_id FK
  }
```

*Figure 2.1 — Sales entities and the order they produce.*

### 2.2 Support and Finance

```mermaid
erDiagram
  customers ||--o{ support_tickets : raises
  orders |o--o{ support_tickets : "concerns"
  orders ||--o| invoices : "billed by"
  customers ||--o{ invoices : owes
  customers |o--o{ payments : pays
  payments ||--o{ payment_allocations : "split into"
  invoices ||--o{ payment_allocations : "settled by"
  invoices ||--o{ credit_notes : "adjusted by"
  invoices ||--o{ refund_requests : "refunded against"
  support_tickets |o--o{ refund_requests : "originates"
  refund_requests |o--o| credit_notes : "paired with"
  support_tickets |o--o| orders : "replacement order"

  support_tickets {
    bigint id PK
    varchar ticket_number UK
    bigint customer_id FK
    bigint order_id FK
    varchar category
    varchar priority
    varchar status
    varchar resolution_type
  }
  invoices {
    bigint id PK
    varchar invoice_number UK
    bigint order_id FK,UK
    numeric total_amount
    numeric amount_paid
    numeric amount_refunded
    numeric amount_credited
    varchar status
    varchar reconciliation_status
  }
  payments {
    bigint id PK
    varchar payment_reference UK
    bigint customer_id FK
    numeric amount
    numeric allocated_amount
    varchar status
  }
  payment_allocations {
    bigint id PK
    bigint payment_id FK
    bigint invoice_id FK
    numeric amount "> 0"
  }
  credit_notes {
    bigint id PK
    varchar credit_note_number UK
    bigint invoice_id FK
    bigint refund_request_id FK "unique when not null"
    numeric amount
  }
  refund_requests {
    bigint id PK
    varchar refund_number UK
    bigint invoice_id FK
    bigint ticket_id FK
    numeric amount
    varchar status
    varchar gateway_reference
  }
  sim_gateway_payouts {
    bigint id PK
    varchar idempotency_key UK
    varchar gateway_reference UK
    numeric amount
  }
```

*Figure 2.2 — Support and Finance entities. `sim_gateway_payouts` deliberately has no foreign
key to our tables: it stands in for an external system's ledger.*

### 2.3 Governance and execution

```mermaid
erDiagram
  users ||--o{ workflow_runs : initiates
  workflow_runs ||--o{ workflow_steps : "consists of"
  workflow_runs ||--o{ tool_executions : performs
  workflow_steps |o--o{ tool_executions : "during"
  workflow_runs ||--o{ llm_calls : makes
  workflow_runs |o--o{ workflow_runs : "parent of"
  workflow_runs |o--o{ approval_requests : requests
  users ||--o{ approval_requests : "requests / decides"
  approval_requests |o--o| tool_executions : "executed by"
  tool_executions ||--o{ audit_logs : "recorded in"
  tool_executions |o--o{ domain_events : emits
  domain_events |o--o{ workflow_runs : triggers
  workflow_runs |o--o{ escalations : raises
  policy_documents ||--|{ policy_chunks : "split into"

  workflow_runs {
    uuid id PK
    varchar idempotency_key "unique per actor"
    bigint actor_user_id FK
    varchar system_config "deterministic|basic_llm|flowops|direct"
    varchar status
  }
  workflow_steps {
    bigint id PK
    uuid run_id FK
    int seq "unique per run"
    varchar node
  }
  tool_executions {
    bigint id PK
    uuid run_id FK
    varchar tool_name
    varchar idempotency_key "unique where succeeded"
    varchar status
  }
  llm_calls {
    bigint id PK
    uuid run_id FK
    varchar model
    int input_tokens
    int output_tokens
  }
  approval_requests {
    uuid id PK
    varchar action_type
    char payload_hash
    bigint requested_by_user_id FK
    bigint decided_by_user_id FK "<> requester"
    varchar status
  }
  business_policies {
    bigint id PK
    varchar policy_key
    int version
    jsonb parameters
    boolean is_active
  }
  policy_documents {
    bigint id PK
    varchar slug
    int version
    varchar trust_level
  }
  policy_chunks {
    bigint id PK
    bigint document_id FK
    tsvector tsv
    vector embedding
  }
  domain_events {
    bigint id PK
    varchar event_type
    varchar status
    int attempts
  }
  escalations {
    bigint id PK
    varchar entity_type
    bigint entity_id
    varchar reason_code
    varchar status
  }
  audit_logs {
    bigint id PK
    varchar action
    char prev_hash
    char row_hash UK
  }
  users {
    bigint id PK
    varchar email UK
    varchar role
  }
```

*Figure 2.3 — Execution trace, approvals, policies, events and audit.*

## 3. Table-by-table specification

Format per table: **Purpose · PK · FKs · Key columns · Constraints · Indexes · Lifecycle ·
Used by**. Standard columns `created_at`, `updated_at` (and `version` where noted) are
omitted from the lists.

### 3.1 Identity

#### `users`
- **Purpose:** Human actors and the single `system` principal used by event handlers.
- **PK:** `id`. **FKs:** none.
- **Key columns:** `email`, `display_name`, `role` (`sales_rep`, `sales_manager`,
  `support_agent`, `finance_analyst`, `finance_manager`, `admin`, `system`, `guest`), `is_active`.
- **Constraints:** `email` unique and lowercase (`CHECK (email = lower(email))`); role CHECK;
  `system` and `guest` never have a password (0012).
- **Indexes:** unique(`email`).
- **Lifecycle:** Seeded; deactivated, never deleted (audit rows reference them). Exception: the
  throw-away `guest` accounts of a public demo (Phase 14), deleted by the scheduled reset.
- **Used by:** all workflows (actor identity, RBAC), approvals (requester/approver).
- **Simplification:** one role per user. Real systems use role sets; documented limitation.

### 3.2 Sales

#### `companies`
- **Purpose:** Organisations: prospects and customers alike. Shared root of the commercial graph.
- **PK:** `id`. **FKs:** none.
- **Key columns:** `name` (as entered), `normalized_name` (lowercase, punctuation and legal
  suffixes like *pvt ltd / limited / inc* removed), `domain`, `industry`.
- **Constraints:** unique(`normalized_name`); unique(`domain`) where not null.
- **Indexes:** the two uniques; GIN trigram index on `normalized_name` for similarity search.
- **Lifecycle:** Created during lead intake; never deleted.
- **Used by:** Sales (dedup, lead intake); all workflows via `customers`.
- **Dedup logic:** exact `normalized_name`/`domain` match → reuse existing company.
  Trigram similarity ≥ 0.8 but not exact → **possible duplicate**: the workflow asks for
  clarification or escalates; it does not silently create a second company.

#### `contacts`
- **Purpose:** People at companies (lead contacts, billing contacts).
- **PK:** `id`. **FKs:** `company_id → companies`.
- **Key columns:** `full_name`, `email`, `phone`, `title`. Email and phone are **PII**,
  redacted from logs, audit diffs and LLM context unless the task needs them.
- **Constraints:** unique(`email`), lowercase CHECK.
- **Indexes:** unique(`email`); (`company_id`).
- **Lifecycle:** Created with leads; never deleted.
- **Used by:** Sales, Support (customer identification by contact email).

#### `products`
- **Purpose:** Catalog. **The only source of prices.** The LLM never states a price.
- **PK:** `id`. **Key columns:** `sku`, `name`, `unit_price`, `is_physical` (hardware that
  ships vs. licences/services), `is_active`.
- **Constraints:** unique(`sku`); `unit_price > 0`.
- **Lifecycle:** Seeded; deactivated, not deleted (historic quote lines reference them).
- **Used by:** Sales (quotes), Orders, Support (replacements).

#### `leads`
- **Purpose:** A company's expressed interest in a product, before qualification.
- **PK:** `id`. **FKs:** `company_id`, `contact_id` (nullable), `product_id`, `created_by → users`.
- **Key columns:** `quantity`, `budget_amount`, `source`, `status`
  (`new|qualified|disqualified|converted`), `qualification_score` (0–100, computed
  deterministically), `disqualification_reason`, `version`.
- **Constraints:** `quantity > 0` when set; `budget_amount >= 0` when set; **partial unique
  (`company_id`, `product_id`) where `status IN ('new','qualified')`**, i.e. at most one open
  lead per company and product. This is the core duplicate-lead guard and it holds even under
  concurrent requests.
- **Indexes:** (`company_id`), (`status`), the partial unique.
- **Lifecycle:** `new → qualified → converted` or `→ disqualified` (see state machines doc).
- **Used by:** Sales.

#### `enquiries` (Phase 14, migration 0011)
- **Purpose:** What an anonymous visitor typed into the public website form. It is the only table
  that holds the visitor's words; runs, tool executions, events, audit rows, escalations and
  emails carry the reference.
- **PK:** `id`. **FKs:** `product_id`; `company_id`, `lead_id`, `quote_id` (nullable: what it became).
- **Key columns:** `reference` (random `ENQ-XXXX-XXXX`, not a counter), `contact_name`,
  `company_name`, `email`, `phone`, `message`, `quantity`, `status`
  (`received|quote_drafted|needs_review|quarantined|closed`), `review_reason`, `hide_identity`
  (public demo: derived records are named after the reference), `received_at`, `cleared_at`.
- **Constraints:** unique(`reference`); `quantity > 0`; lowercase email;
  `needs_review` requires a `review_reason`.
- **Lifecycle:** see state machines §3.1a. The personal columns are cleared by retention, by
  erasing the contact, or by `erase_enquiry` on request.
- **Used by:** Sales.

#### `demo_install` (Phase 14, migration 0012)
- **Purpose:** The marker of a public demo database. One row (`name = 'demo'`) when, and only when,
  the database was marked while it held no business records (`python -m app.demo sync`). The
  scheduled reset, which deletes business records, refuses to run without it.
- **PK:** `name`. **Key columns:** `marked_at`, `last_reset_at`, `resets`.
- **Privileges:** the application role may read it, never insert or update it (only the owner
  writes it), so nothing reachable through the API can turn a database into a demo.
- **Used by:** the worker (is a reset due?), `app/demo/reset.py`. See 05 §8.

#### `opportunities`
- **Purpose:** A qualified lead being actively sold.
- **PK:** `id`. **FKs:** `lead_id` (unique: one opportunity per lead), `company_id`, `owner_id → users`.
- **Key columns:** `stage` (`prospecting|quoted|won|lost`), `expected_value`, `version`.
- **Constraints:** unique(`lead_id`); stage CHECK.
- **Lifecycle:** created from a qualified lead; `won` when a quote is accepted.
- **Used by:** Sales.

#### `quotes`
- **Purpose:** A priced offer with an approval state.
- **PK:** `id`. **FKs:** `opportunity_id`, `approval_request_id` (nullable), `created_by`.
- **Key columns:** `quote_number`, `revision`, `status`
  (`draft|pending_approval|approved|rejected|accepted|expired|superseded`), `subtotal`,
  `discount_pct`, `discount_amount`, `tax_rate`, `tax_amount`, `total`, `valid_until`, `version`.
- **Constraints:** unique(`quote_number`); `0 <= discount_pct <= 100`;
  `total = subtotal - discount_amount + tax_amount` (DB-level arithmetic check);
  all amounts `>= 0`; **partial unique (`opportunity_id`) where
  `status IN ('draft','pending_approval','approved')`**, i.e. one live quote per opportunity.
- **Indexes:** (`opportunity_id`), (`status`).
- **Lifecycle:** see state machines; amounts are immutable once `pending_approval`. A change
  creates a new revision and supersedes the old quote.
- **Used by:** Sales; approval workflow (discount approvals).

#### `quote_lines`
- **Purpose:** Line items; **snapshot** of unit price at quote time (catalog prices may change later).
- **PK:** `id`. **FKs:** `quote_id`, `product_id`.
- **Constraints:** `quantity > 0`; `line_total = quantity * unit_price`; unique(`quote_id`, `product_id`).
- **Used by:** Sales, order creation.

#### `customers`
- **Purpose:** The billing relationship. Separate from `companies` because only buying
  companies have payment terms, credit holds and invoices.
- **PK:** `id`. **FKs:** `company_id` (unique), `billing_contact_id → contacts` (nullable).
- **Key columns:** `customer_number`, `payment_terms_days`, `credit_hold`.
- **Constraints:** unique(`company_id`), unique(`customer_number`), `payment_terms_days IN (0,15,30,45,60)`.
- **Lifecycle:** created on first accepted quote (or seeded); never deleted.
- **Used by:** all three workflows. This is the main shared entity.

#### `orders`
- **Purpose:** A confirmed sale or a zero-value replacement shipment.
- **PK:** `id`. **FKs:** `customer_id`, `quote_id` (nullable), `parent_order_id → orders`
  (nullable), `source_ticket_id → support_tickets` (nullable), `created_by`.
- **Key columns:** `order_number`, `order_type` (`standard|replacement`), `status`
  (`created|shipped|delivered|cancelled`), `subtotal`, `tax_amount`, `total_amount`,
  `ordered_at`, `delivered_at`, `version`.
- **Constraints:**
  - unique(`order_number`); **unique(`quote_id`) where not null**: one order per quote, so
    accepting the same quote twice cannot create two orders.
  - `order_type = 'replacement'` ⇒ `parent_order_id`, `source_ticket_id` not null and `total_amount = 0`.
  - **unique(`source_ticket_id`) where `order_type = 'replacement'`**: one replacement per ticket.
  - `status = 'delivered'` ⇒ `delivered_at` not null.
- **Indexes:** (`customer_id`), (`status`), (`parent_order_id`), the partial uniques.
- **Note:** `orders.source_ticket_id → support_tickets` and `support_tickets.order_id → orders`
  form a **circular FK**. It is created with `ALTER TABLE … ADD CONSTRAINT` after both tables
  exist (Alembic `use_alter=True`).
- **Lifecycle:** shipping is simulated: seed data and an admin-only `mark_order_delivered`
  tool set `delivered_at`. There is no logistics module.
- **Used by:** Sales (creates), Finance (invoices), Support (investigates, replaces).

#### `order_lines`
- Mirrors `quote_lines` for orders; unique(`order_id`, `product_id`); `line_total = quantity * unit_price`.

### 3.3 Support

#### `support_tickets`
- **Purpose:** A customer issue and its resolution.
- **PK:** `id`. **FKs:** `customer_id` (nullable at intake if unidentified), `contact_id`,
  `order_id` (nullable), `assigned_to → users`, `created_by`.
- **Key columns:** `ticket_number`, `channel`, `subject`, `description` (**untrusted
  customer-authored text**, ≤ 5,000 chars), `category`
  (`damaged_item|wrong_item|missing_item|late_delivery|billing_dispute|refund_request|general_inquiry`),
  `priority` (`low|medium|high|urgent`), `status`
  (`open|in_progress|pending_approval|resolved|escalated|closed`), `resolution_type`
  (`replacement|refund|credit_note|information|no_action|escalated`), `resolution_summary`,
  `resolved_at`, `version`.
- **Constraints:** `status = 'resolved'` ⇒ `resolution_type` and `resolved_at` not null.
- **Indexes:** (`customer_id`), (`order_id`), (`status`, `priority`).
- **Priority** is computed by rules (category, order value vs
  `support.high_value_order_threshold_inr`, age). An LLM urgency signal may be *one input*,
  never the sole determinant.
- **Used by:** Support; Finance (refund and credit-note provenance).

### 3.4 Finance

#### `invoices`
- **Purpose:** The amount a customer owes for one order.
- **PK:** `id`. **FKs:** `order_id` (**unique**: one invoice per order), `customer_id`.
- **Key columns:** `invoice_number`, `status` (`issued|partially_paid|paid|void`),
  `issue_date`, `due_date`, `subtotal`, `tax_amount`, `total_amount`, `amount_paid`,
  `amount_refunded`, `amount_credited`, `currency`, `reconciliation_status`
  (`unreconciled|reconciled|needs_review`), `reconciled_at`, `version`.
- **Money invariants (CHECK constraints):**
  - `total_amount = subtotal + tax_amount` and `total_amount > 0`
  - `amount_paid >= 0`, `amount_refunded >= 0`, `amount_credited >= 0`
  - `amount_refunded <= amount_paid`: you cannot refund money you did not receive
  - `amount_paid - amount_refunded + amount_credited <= total_amount`: net cash received
    plus credits can never exceed what was billed
  - `due_date >= issue_date`
  - `status_matches_amounts`: the payment status cannot disagree with the amounts. With
    `outstanding` as defined below and `net_paid = amount_paid - amount_refunded`:
    `void` ⇒ `amount_paid = 0`; `paid` ⇒ `outstanding = 0`; `partially_paid` ⇒
    `outstanding > 0 AND net_paid > 0`; `issued` ⇒ `outstanding > 0 AND net_paid = 0`.
    `paid` therefore means **settled** (nothing outstanding, by payment and/or credit), not
    "fully paid in cash". A service that updates an amount but forgets the status fails at
    commit instead of producing a "paid" invoice with money outstanding.
- **Derived value:** `outstanding = total_amount - amount_credited - (amount_paid - amount_refunded)`,
  which is ≥ 0 by the last invariant. Exposed via a SQL view `invoice_balances`.
- **Denormalization note:** `amount_paid` duplicates `SUM(payment_allocations.amount)`.
  It is kept because it lets the CHECK constraints above guard against over-allocation even
  if service code is buggy. It is updated only in the same transaction as the allocation,
  under `SELECT … FOR UPDATE`, and an invariant test plus the verification step compare it
  with the sum.
- **Why one invoice per order:** prevents duplicate invoicing from retries or a redelivered
  `order.created` event. Partial/instalment invoicing is out of scope (limitation).
- **Used by:** Finance; Support (refund eligibility needs paid amounts).

#### `payments`
- **Purpose:** Money received (imported bank/UPI records; simulated).
- **PK:** `id`. **FKs:** `customer_id` (nullable: unknown payer).
- **Key columns:** `payment_reference` (bank transaction reference), `amount`,
  `received_at`, `payer_name`, `memo` (**untrusted text**), `method`
  (`bank_transfer|upi|card|cheque`), `status`
  (`unmatched|partially_allocated|allocated|flagged_duplicate|needs_review`),
  `allocated_amount`, `currency`, `version`.
- **Constraints:** unique(`payment_reference`), so importing the same bank record twice is
  impossible; `amount > 0`; `0 <= allocated_amount <= amount`; `status_matches_allocation`:
  `unmatched` ⇒ `allocated_amount = 0`, `partially_allocated` ⇒ `0 < allocated_amount < amount`,
  `allocated` ⇒ `allocated_amount = amount` (`flagged_duplicate` and `needs_review` are not
  tied to an amount).
- **Suspected duplicates** (different reference, same customer + amount + invoice reference
  within `finance.duplicate_payment_window_days`) are **flagged and escalated, not auto-allocated**.
- **Indexes:** (`customer_id`, `received_at`), (`status`).

#### `payment_allocations`
- **Purpose:** Many-to-many link: which part of which payment settles which invoice.
- **PK:** `id`. **FKs:** `payment_id`, `invoice_id`, `tool_execution_id`.
- **Constraints:** `amount > 0`; unique(`payment_id`, `invoice_id`). Aggregate limits
  (`Σ per payment ≤ payment.amount`, `Σ per invoice ≤ outstanding`) are enforced by the
  service under row locks *and* backstopped by the CHECKs on `payments.allocated_amount` and
  the invoice invariants.
- **Lifecycle:** immutable; reversal of allocations is out of MVP scope (documented).

#### `credit_notes`
- **Purpose:** A reduction of the amount billed on an invoice.
- **PK:** `id`. **FKs:** `invoice_id`, `refund_request_id` (nullable, **unique** when set),
  `source_ticket_id` (nullable), `approval_request_id` (nullable), `created_by`.
- **Key columns:** `credit_note_number`, `amount`, `reason_code`, `reason_text`, `status`
  (`issued|void`), `issued_at`.
- **Constraints:** `amount > 0`; issuing increments `invoices.amount_credited` in the same
  transaction (so the invoice CHECKs bound it).
- **Lifecycle:** rows are created only when issued. A *proposed* credit note awaiting approval
  lives in `approval_requests.payload`, not here. This keeps "recommended" and "issued"
  separate by construction.

#### `refund_requests`
- **Purpose:** Money to be returned to a customer, with its full lifecycle. The difference
  between *recommending* a refund (`requested`/`pending_approval`) and *issuing* one
  (`processed`) is an explicit state.
- **PK:** `id`. **FKs:** `invoice_id`, `ticket_id` (nullable), `approval_request_id`
  (nullable), `requested_by → users`.
- **Key columns:** `refund_number`, `amount`, `reason_code`, `status`
  (`requested|pending_approval|approved|processing|processed|rejected|failed`),
  `gateway_reference`, `processed_at`, `failure_reason`, `version`.
- **Constraints:** `amount > 0`; **partial unique (`ticket_id`) where `status NOT IN
  ('rejected','failed')`**: one live refund per ticket, so retries cannot double-refund;
  `status = 'processed'` ⇒ `gateway_reference` and `processed_at` not null.
- **Processing** (in one transaction, after the gateway confirms): status `processed`,
  `invoices.amount_refunded += amount`, a paired credit note for the same amount
  (`amount_credited += amount`), approval `executed`. Pairing keeps the invoice identity
  balanced: net billed and net cash both drop by the refund.
- **Refund vs credit note rule:** a refund requires money actually received
  (`amount <= amount_paid - amount_refunded`). For an unpaid invoice, the correct remedy is a
  credit note. The policy engine enforces this and the support playbook proposes accordingly.

#### `sim_gateway_payouts`
- **Purpose:** Simulated external payout provider's ledger. Accessed **only** through
  `GatewayClient` on a **separate connection and transaction**, so it behaves like an external
  system that cannot join our transactions.
- **Key columns:** `idempotency_key` (unique), `refund_number`, `amount`, `status`,
  `gateway_reference` (unique). A repeated key returns the original record.
- **Fault injection:** configurable timeout-after-commit, failure and latency, for reliability tests.

### 3.5 Governance

#### `business_policies`
- **Purpose:** Versioned, machine-evaluated business rules. **The only authority** for
  thresholds and limits.
- **PK:** `id`. **Key columns:** `policy_key`, `version`, `domain`, `description`,
  `parameters` (JSONB, validated by a per-key Pydantic model at load; malformed policy =
  startup failure), `is_active`, `effective_from`, `created_by`.
- **Constraints:** unique(`policy_key`, `version`); **partial unique (`policy_key`) where
  `is_active`**: exactly one active version.
- **Lifecycle:** append-only: a change inserts a new version and deactivates the old one in
  one transaction. Every policy decision records `policy_key@version`, so past decisions stay
  explainable after thresholds change.
- **Initial policies** (seeded from `config/policies.yaml`; values are defaults, not claims
  about real businesses):

| Key | Default | Meaning |
|---|---|---|
| `sales.lead_min_qualification_score` | 60 | Minimum deterministic score to qualify a lead |
| `sales.quote_discount_auto_approve_max_pct` | 10 | Discounts above this need `sales_manager` approval |
| `sales.quote_discount_hard_cap_pct` | 25 | Discounts above this are denied outright |
| `sales.quote_validity_days` | 30 | Quote expiry |
| `sales.gst_rate` | 0.18 | Simulated tax rate |
| `customer.credit_hold_blocks_orders` | true | Orders cannot be created for customers on credit hold |
| `support.return_window_days` | 30 | Refund/replacement eligibility, counted from `delivered_at` |
| `support.refund_auto_approve_limit_inr` | 10000 | Refunds above this need `finance_manager` approval |
| `support.high_value_order_threshold_inr` | 100000 | Raises ticket priority |
| `finance.credit_note_auto_approve_limit_inr` | 5000 | Standalone credit notes above this need `finance_manager` approval |
| `finance.duplicate_payment_window_days` | 7 | Window for suspected-duplicate detection |
| `finance.payment_match_tolerance_inr` | 1.00 | Absolute tolerance for amount matching (rounding) |
| `finance.default_payment_terms_days` | 30 | Invoice due date default |
| `approvals.expiry_hours` | 72 | Pending approvals expire after this |

#### `policy_documents` and `policy_chunks`
- **Purpose:** Policy prose for retrieval (synthetic documents in `benchmark/datasets/policy_docs/`).
- **`policy_documents`:** `slug`, `version`, `title`, `domain`, `trust_level`
  (`reviewed_internal|unreviewed`), `content_hash`, `source_path`; unique(`slug`, `version`).
- **`policy_chunks`:** `document_id`, `chunk_index`, `heading_path`, `text`,
  `tsv` (`tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED`),
  `embedding vector(384)`, `token_count`; unique(`document_id`, `chunk_index`).
- **Indexes:** GIN(`tsv`). **No ANN (HNSW) index at MVP scale:** a few hundred chunks are
  searched exactly faster than an approximate index can be justified. An HNSW index becomes
  appropriate around 10⁵+ chunks, trading exactness for speed.
- **Used by:** `retrieval` (Config C's understanding and explanation steps; B gets policy text in its prompt).

#### `approval_requests`
- **Purpose:** A human authorization request bound to one exact action.
- **PK:** `id` (UUID). **FKs:** `requested_by_user_id`, `requested_by_run_id` (nullable),
  `decided_by_user_id` (nullable), `executed_tool_execution_id` (nullable).
- **Key columns:** `action_type` (`quote.discount`, `refund.process`, `credit_note.issue`),
  `entity_type`, `entity_id`, `payload` (frozen canonical JSON of the action args),
  `payload_hash` (SHA-256), `amount`, `reason`, `policy_refs`, `required_role`, `status`
  (`pending|approved|rejected|expired|executed|cancelled`), `decided_at`, `decision_note`,
  `expires_at`, `executed_at`, `version`.
- **Constraints:**
  - `decided_by_user_id <> requested_by_user_id`: **four-eyes rule at the database level**.
    In SQL this CHECK passes while `decided_by_user_id` is NULL, which is the intended behaviour.
  - `status IN ('approved','rejected','executed')` ⇒ `decided_by_user_id`, `decided_at` not null.
  - `status = 'executed'` ⇒ `executed_at` not null.
  - **partial unique (`action_type`, `entity_type`, `entity_id`, `payload_hash`) where
    `status = 'pending'`**: retries reuse the pending request instead of spamming approvers.
- **Indexes:** (`status`, `required_role`), (`entity_type`, `entity_id`).
- **Used by:** all workflows with approval-gated actions; the approval queue UI.

#### `escalations`
- **Purpose:** A hand-off to a human queue when the system cannot or should not decide.
  It is a *state change* the benchmark can measure, not a sentence in a response.
- **Key columns:** `workflow_run_id` (nullable), `entity_type` and `entity_id` (both nullable:
  an escalation such as `suspicious_input` may concern no single entity; `entity_id` is text
  so it can hold an integer id or a UUID), `reason_code`
  (`ambiguous_match`, `missing_information`, `possible_duplicate`, `suspected_duplicate_payment`,
  `low_confidence`, `llm_output_invalid`, `llm_unavailable`, `tool_failure`,
  `retry_exhausted`, `verification_failed`, `suspicious_input`, `event_dead_lettered`),
  `details` (JSONB), `assigned_role`, `status` (`open|acknowledged|resolved`), `resolved_by`, `resolved_at`.
- **Constraints:** partial unique (`entity_type`, `entity_id`, `reason_code`) where
  `status = 'open'`: no duplicate open escalations for the same issue.
- **Distinction from approvals:** an approval asks a human to authorize a *specific proposed
  action*. An escalation hands over a *decision the system declined to make*. They are measured
  separately.

### 3.6 Execution and observability

#### `workflow_runs`
- **Purpose:** One end-to-end handling of one request. The root of the execution trace.
- **PK:** `id` (UUID). **FKs:** `actor_user_id`, `parent_run_id` (nullable),
  `trigger_event_id → domain_events` (nullable).
- **Key columns:** `idempotency_key`, `request_hash`, `system_config`
  (`deterministic|basic_llm|flowops|direct`), `channel` (`api|ui|benchmark|event`),
  `request_text`, `request_payload` (JSONB), `workflow_type`
  (`sales|support|finance|cross`), `intent`, `status`
  (`received|running|awaiting_approval|completed|needs_clarification|escalated|rejected|failed|cancelled`),
  `current_node`, `outcome` (JSONB: verified result summary), `error_code`, `error_detail`,
  `started_at`, `finished_at`, `llm_input_tokens`, `llm_output_tokens`, `llm_cost_usd`, `version`.
- **Constraints:** unique(`actor_user_id`, `idempotency_key`). NULL keys never collide, as
  NULLs are distinct in unique indexes.
- **Indexes:** (`status`), (`created_at`), (`parent_run_id`).
- **Note:** UI direct actions also create a (single-step) run with `system_config = 'direct'`,
  so *every* tool execution belongs to a run.

#### `workflow_steps`
- **Purpose:** One node execution within a run (timeline rows in the UI).
- **Key columns:** `run_id`, `seq`, `node`, `status` (`started|succeeded|failed|skipped|interrupted`),
  `attempt`, `input_summary`, `output_summary` (redacted JSONB: observable facts, never hidden
  reasoning), `error_code`, `error_detail`, `started_at`, `finished_at`, `duration_ms`.
- **Constraints:** unique(`run_id`, `seq`).

#### `tool_executions`
- **Purpose:** Every attempted tool call, successful or not. Primary evidence for tool-selection,
  argument and unauthorized-action metrics.
- **Key columns:** `run_id`, `step_id`, `tool_name`, `tool_version`, `actor_user_id`,
  `idempotency_key`, `args_redacted` (JSONB), `args_hash`, `status`
  (`rejected_unknown_tool|validation_failed|unauthorized|policy_denied|approval_required|succeeded|failed|verification_failed`),
  `policy_decision` (JSONB with refs), `approval_request_id`, `result` (JSONB), `error_code`,
  `error_detail`, `attempt`, `started_at`, `finished_at`, `duration_ms`.
- **Constraints:** **partial unique (`idempotency_key`) where `status = 'succeeded'`**.
  Failed attempts are kept as separate rows, so retries remain visible.
- **Write timing:** a successful row is written **inside** the business transaction. A
  failed/blocked row is written in a **separate** transaction after rollback (otherwise the
  rollback would erase the evidence).

#### `llm_calls`
- **Purpose:** Cost, latency and reliability evidence for every model call.
- **Key columns:** `run_id`, `step_id`, `provider`, `model`, `purpose`
  (`understand|select|disambiguate|explain|tool_loop`), `prompt_version`, `input_tokens`,
  `output_tokens`, `cache_read_tokens`, `latency_ms`, `cost_usd`, `status`
  (`ok|timeout|rate_limited|invalid_output|provider_error|refused`), `attempt`,
  `request_hash`, `output_json` (validated output only; raw prompts are not stored, to limit PII
  retention), `error_detail`.

#### `domain_events` (transactional outbox)
- **Purpose:** Durable hand-off between departments (ADR-0008).
- **Key columns:** `event_type`, `aggregate_type`, `aggregate_id`, `payload`, `status`
  (`pending|processing|processed|failed|dead`), `attempts`, `available_at`, `last_error`,
  `causation_tool_execution_id`, `processed_at`.
- **Indexes:** (`status`, `available_at`) for the claim query
  `… WHERE status IN ('pending','failed') AND available_at <= now() ORDER BY id FOR UPDATE SKIP LOCKED LIMIT n`.

#### `audit_logs`
- **Purpose:** Append-only, hash-chained record of business writes and blocked/failed attempts.
- **PK:** `id` (BIGINT identity, monotonic). **Key columns:** `occurred_at`, `actor_type`
  (`user|system|workflow`), `actor_user_id`, `run_id`, `tool_execution_id`, `action`,
  `entity_type`, `entity_id` (text: integer ids and UUIDs), `changes` (redacted before/after JSONB), `policy_passed`,
  `policy_refs`, `approval_required`, `approval_request_id`, `outcome`
  (`succeeded|failed|blocked`), `prev_hash`, `row_hash`.
- **Constraints:** unique(`row_hash`); triggers reject `UPDATE`, `DELETE` and `TRUNCATE`
  for every role, including the owner; the application role has only `INSERT`/`SELECT`.
- **Indexes:** (`entity_type`, `entity_id`), (`run_id`), (`occurred_at`).

#### Library-owned tables (not in Alembic)
LangGraph's PostgreSQL checkpointer creates its own tables (`checkpoints`, `checkpoint_blobs`,
`checkpoint_writes`, `checkpoint_migrations`) via its `setup()` call. They hold *resumption
state* for the Config C graph only. They are not business data and not the source of truth
(ADR-0003).

## 4. Why relational, and when a document store would help

The domain is a web of references with integrity requirements: an invoice must point to a real
order, a refund must not exceed money received, an approval must not be decided by its
requester. Foreign keys, CHECK constraints, unique partial indexes and multi-row transactions
let **the database itself** reject invalid states, independent of application bugs or LLM
mistakes. A document database would make those guarantees the application's job.

Document-style storage *is* useful for genuinely schemaless, read-mostly payloads. We use
PostgreSQL `JSONB` for exactly those: policy parameters, step summaries, frozen approval
payloads, audit diffs. A separate document database would add a second consistency boundary
with no corresponding benefit (ADR-0002).
