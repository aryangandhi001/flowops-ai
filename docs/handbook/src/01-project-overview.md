# 1. Project Overview

> **Chapter status.** Current through Phase 10 (2026-11-21). Phases 1–9 are complete: design, data
> foundation, deterministic workflows (Config A), the LLM layer and retrieval, Configs B and C,
> FlowOps-Bench with held-out results, hardening, the dashboard, Docker and CI. §1.7 lists every
> capability with its status and evidence, re-checked in the Phase 10 review.

## 1.1 What FlowOps AI is

FlowOps AI is a backend platform that carries out business requests for three connected
departments of a (synthetic) B2B company that sells software licences and point-of-sale
hardware in India: **Sales**, **Customer Support** and **Finance**.

A request can be free text ("ABC Technologies says two of the ten scanners on ORD-1001 arrived
cracked, they'd like the money back rather than new ones") or a structured form. The platform:

1. works out which department workflow the request belongs to and what it asks for;
2. finds the records involved (customer, order, invoice, ticket) in the shared database;
3. looks up the business policies that apply (return window, refund limits, discount caps);
4. decides which of a small set of **permitted** actions to take;
5. executes those actions through **one guarded write path** that checks permissions, policy,
   approvals and idempotency;
6. pauses for a **human approval** when policy requires one;
7. **verifies** by reading the database back that the intended end state really exists;
8. writes an **append-only, hash-chained audit trail** of everything it did or was blocked
   from doing.

The second half of the project is **FlowOps-Bench**, an evaluation designed *before* the system
was built (Chapter 12). It compares three ways of driving the same tools over the same
database: pure deterministic automation (Config A), a basic "let the LLM call tools" agent
(Config B), and the FlowOps architecture (Config C), which uses the LLM only inside a
deterministic control layer.

**What FlowOps AI is not.** It is not a chatbot, not a CRM or ERP replacement, not a general
autonomous agent, and not production software. It has no real customers, no real payment
gateway, no email integration and no production authentication. These limits are deliberate
and are listed in §1.6 and Chapter 18.

## 1.2 The business problem: departments that do not share state

In many small and mid-sized companies, the three departments work in separate tools: a CRM for
Sales, a helpdesk for Support, an accounting package or spreadsheets for Finance. The same
real-world facts then exist in several copies:

- Sales closes a deal and creates an order. Finance must be told so it can invoice. If the
  hand-off is an email, it can be forgotten, done twice, or done with the wrong amount.
- A customer reports a damaged delivery. Support must find the right order, check whether it
  is inside the return window, check what was invoiced and paid, and then either ship a
  replacement or arrange a refund. The facts needed sit in three systems.
- A payment arrives with the memo "inv 1008". Finance must match it to the right invoice,
  notice when the same payment appears twice, and keep each invoice's status consistent with
  the money actually received.

The typical failures are not exotic: **duplicate records** (two leads for the same company, a
refund paid twice after a retry), **inconsistent state** (an invoice marked paid while money is
outstanding), **unauthorized actions** (a large refund nobody with authority approved), and
**untraceable decisions** (nobody can say why a credit note was issued).

FlowOps AI addresses these with one design decision above all others: **the three departments
share one PostgreSQL database**. The order Sales creates is the same row Finance invoices and
Support later investigates. There is no synchronization because there is nothing to
synchronize. Hand-offs between departments (order created → invoice it) are durable rows in
the same database, written in the same transaction as the change that caused them
(Chapter 2 §2.9, the *transactional outbox*).

## 1.3 Why workflow orchestration

A *workflow* is a sequence of steps with a defined start, defined end states and rules for
moving between them. *Orchestration* means one component drives the steps, keeps track of where
each run is, and decides what happens on success, failure, or a pause.

Business processes are naturally workflows: a refund is *requested*, maybe *pending approval*,
then *approved*, *processing* at the payment provider, and finally *processed* (or *rejected*,
or *failed*). Making these states explicit buys four things:

| Without explicit workflow state | With it |
|---|---|
| "Is this refund done?" requires reading logs or asking someone | A `status` column answers it, and a CHECK constraint guarantees the value is legal |
| A retry after a crash may redo finished work | The run knows which step finished; each step is idempotent |
| An approval is an email that may or may not have happened | The run is in `awaiting_approval`; the approval is a database row with an approver and a timestamp |
| Failures are silent | A failure is a terminal state (`failed`, `escalated`) with a reason code |

FlowOps models two kinds of state: the **workflow run** (received → running →
awaiting_approval → completed / escalated / failed / …) and the **business entities** (lead,
quote, order, ticket, invoice, payment, refund, approval). The state machines are designed in
`03` (Appendix A). Their *values* are already enforced by the database (**Implemented ·
Tested**). Their *transitions* are enforced in code since Phase 3 (**Implemented · Tested**).

## 1.4 Why AI, and why not *only* AI

Conventional automation (rules, regular expressions, fixed forms) is exact, cheap, fast and
predictable. It breaks on language it was not written for:

- paraphrase: "send the money back" vs "I want a refund" vs "reverse the charge";
- negation: "**not** a refund, just send a new one";
- missing or messy references: "the scanners we got last week" instead of `ORD-1001`;
- free-text memos on payments: "part pymt inv1004 balance next wk".

A large language model (LLM) handles exactly these: it maps varied language to a fixed set of
meanings. That is where FlowOps uses it, and **only** there:

- **understanding** a request: intent, entities, stated preferences, ambiguity;
- **choosing between options the code has already found eligible**, when the choice depends on
  language (the customer prefers a refund to a replacement);
- **writing explanations** for humans, checked so every amount and ID it mentions exists in the
  structured outcome.

Everything that must be exact stays deterministic: money arithmetic, permissions, policy
thresholds, approvals, state transitions, idempotency and verification. The reason is simple:
an LLM produces a *probable* next token. A refund limit must never depend on a probable token.
`ADR-0005` calls this the **bounded action space**: code computes what is allowed, the model may
only choose among those options, and every choice passes the same checks as a human's request.

The project then tests this claim instead of asserting it. Config A shows what pure rules
achieve, Config B shows what an unconstrained tool-calling LLM achieves, and Config C shows
whether the combination is better (Chapter 12). **No benchmark has been run yet**; the claim is
a hypothesis until it has.

## 1.5 The three departments and their responsibilities

| Department | Responsibilities in FlowOps | Key records | Roles |
|---|---|---|---|
| **Sales** | Capture leads without creating duplicates; qualify them with a deterministic score; open opportunities; build quotes from catalog prices with GST; apply discounts within policy (manager approval above 10 %, denied above 25 %); turn an accepted quote into an order | `companies`, `contacts`, `leads`, `opportunities`, `quotes`, `quote_lines`, `customers`, `orders`, `order_lines`, `products` | `sales_rep`, `sales_manager` |
| **Customer Support** | Create and classify tickets; find the right customer and order (including when several match); check eligibility (30-day return window from delivery); resolve with information, a zero-value replacement order, a refund, or a credit note; escalate what it should not decide | `support_tickets`, plus reads of orders and invoices | `support_agent` |
| **Finance** | Invoice every non-zero order exactly once; record payments; match them to invoices (flag ambiguous matches and suspected duplicates); reconcile; process refunds through a payout gateway; issue credit notes; keep every invoice's status consistent with its amounts | `invoices`, `payments`, `payment_allocations`, `refund_requests`, `credit_notes`, `sim_gateway_payouts` | `finance_analyst`, `finance_manager` |

Two further roles exist: `admin` (manages policies and simulated logistics, **cannot approve
money movements**) and `system` (the principal used by background event handlers, with a narrow
permission set). The role → permission matrix is in Chapter 14 §14.3; it is **Implemented ·
Tested**.

The departments are connected through shared records:

- An accepted **quote** becomes an **order** (Sales). The order emits `order.created`, and
  Finance's handler generates the **invoice**, exactly one per order, enforced by a unique
  constraint.
- A **ticket** refers to an **order**. A refund on that ticket is a **refund request** against
  the order's **invoice**. Processing it moves money through the gateway and adjusts the
  invoice's `amount_refunded`.
- A **replacement order** created by Support refers back to its ticket and parent order. It has
  a total of zero, and the invoice handler skips zero-value orders.
- A **payment** recorded by Finance emits `payment.recorded`, and a deterministic matcher
  allocates it or flags it for a human.

## 1.6 Objectives, scope and limitations

**Engineering objectives** (from the original specification, restated as checkable goals):

1. Three interconnected workflows over one shared, constraint-protected data model.
2. A single guarded write path: every business write is validated, authorized,
   policy-checked, approval-gated where required, idempotent, verified and audited.
3. Bounded LLM use with validated structured output, deterministic fallbacks and explicit
   escalation, so the system keeps working, or fails safely, when the model is wrong or absent.
4. A pre-registered benchmark with outcome-based, deterministic grading, held-out scenarios and
   honest statistics.
5. A dashboard that shows runs, approvals, audit and benchmark results from real APIs.
6. Reproducible setup, CI, and this handbook.

**In scope for the MVP:** the 29-table schema; sales, support and finance core paths; the
executor, policy engine, approvals and audit; the outbox with two event handlers; a simulated
payout gateway; Configs A, B and C; hybrid retrieval over policy text; 180 benchmark scenarios;
a React dashboard; Docker Compose and CI (`08`, "MVP cut line").

**Explicitly out of scope** (each is a limitation discussed in Chapter 18): real payment
gateways and banks; email, CRM or ERP integrations; multi-currency; real tax computation
(GST is a flat simulated 18 %); production authentication (passwords were added on 2026-11-22
and MFA in Phase 13; single sign-on was not); multi-tenancy; horizontal scaling; real customer data.

**Known limitations already visible:**

- The data is synthetic and the benchmark was designed by the same people who built the system.
  Both are structural biases (`06` §1).
- Accounts are email + password managed by an admin, with two-step sign-in for admins and approvers
  (no single sign-on). The passwordless development sign-in exists only outside production mode.
- One currency (INR), one tax rate, one company.
- Built on one machine with a user-space PostgreSQL (no Docker there); the Docker path is verified in CI.

## 1.7 Complete system capabilities and their status

| Capability | Status | Where / evidence |
|---|---|---|
| Shared relational data model: 29 tables, 107 CHECK constraints, 8 partial unique indexes, business-number sequences, audit trigger, `invoice_balances` view | **Implemented · Tested** | `backend/app/models/`, `backend/migrations/versions/0001_initial_schema.py`; `test_constraints.py`, `test_migrations.py` |
| Two database roles; application cannot DELETE anything or UPDATE the audit log | **Implemented · Tested** | migration grants, `scripts/db.sh`; `test_privileges.py` |
| Versioned business-policy catalog with typed parameters | **Implemented · Tested** | `backend/app/policies/catalog.py`, `config/policies.yaml`; `test_unit.py` |
| Idempotent seed loader for policies and a synthetic base world | **Implemented · Tested** | `backend/app/seed/loader.py`; `test_seed.py` |
| API skeleton: app factory, health and readiness, problem+json errors | **Implemented · Tested** | `backend/app/main.py`, `api/`; `test_api.py` |
| Development JWT authentication; RBAC permission matrix read from the DB role | **Implemented · Tested** | `core/security.py`, `api/deps.py`; `test_api.py`, `test_rbac_parity.py` |
| Structured JSON logging with redaction; `request_id`/`run_id` correlation; `/metrics/summary` | **Implemented · Tested** | `observability/`, `api/routes/metrics.py`; `test_unit.py`, `test_observability.py` |
| Money arithmetic with `Decimal`, injectable clock, company-name normalization | **Implemented · Tested** | `core/money.py`, `core/clock.py`, `core/text.py`; `test_unit.py` |
| Domain services with transition tables (sales, support, finance) | **Implemented · Tested** | `backend/app/services/`; `test_state_machines.py` (every transition pair, parity with `03`) |
| ToolExecutor, policy engine, approvals, hash-chained audit writer | **Implemented · Tested** | `tools/executor.py`, `policies/engine.py`, `approvals/service.py`, `audit/chain.py`; `test_executor_refunds.py`, `test_policy_engine.py`, `test_audit_chain.py`, `test_concurrency.py` |
| Transactional outbox, worker, `order.created` / `payment.recorded` handlers | **Implemented · Tested** | `outbox/dispatcher.py`, `worker.py`; `test_outbox.py`, `test_payments.py` |
| Simulated payout gateway and stuck-payout reconciler | **Implemented · Tested** | `gateway/simulated.py`, `outbox/reconciler.py`; `test_reconciliation.py`. Fault injection at every payout crash point: **Tested** (Phase 7, `test_payout_crash_points.py`) |
| Config A rule parser and playbooks; workflow runs with step trace; approval resume | **Implemented · Tested** | `workflows/`; `test_config_a.py`, `test_config_a_parser.py` |
| API endpoints: workflow runs, direct actions, approvals, reads for the dashboard, audit verification, metrics; every route's auth classified | **Implemented · Tested** | `api/routes/`; `test_api_actions.py`, `test_api_reads.py`, `test_route_security.py` |
| LLM client (provider protocol; OpenAI-compatible, Anthropic, scripted and fault-injecting adapters; retry / one repair / typed failure; cost; `llm_calls`) | **Implemented · Tested** | `backend/app/llm/`; `test_llm.py`, `test_llm_anthropic.py`; Chapter 6 |
| Agent tasks `understand`, `disambiguate`, `select_option`, `explain` with grounding checks and fallbacks | **Implemented · Tested**; called by Config C since Phase 5 | `backend/app/agents/`; `test_agents.py`; live: `make test-live` |
| Policy-prose retrieval: ingestion, FTS / vector / hybrid RRF, 60-query evaluation | **Implemented · Tested**; measured | `backend/app/retrieval/`; `test_retrieval.py`; `benchmark/reports/retrieval-20261113-1432.md`; Chapter 7 |
| Retrieved text in prompts with citations | **Not built** (post-MVP): retrieval works and is measured, but no workflow uses it; an import contract enforces that | Chapter 7 §7.9 |
| Learning experiments: tokenization, attention toy, LangChain comparison, LLM call trace | **Implemented** (isolated; not app code) | `experiments/`; Chapters 5, 6, 8 |
| LangGraph orchestration (Config C) and basic tool loop (Config B) | **Implemented · Tested** (scripted model) and **measured** on FlowOps-Bench with `qwen2.5:3b` (Chapter 12 §12.15; live smoke run §10.13) | `backend/app/workflows/config_c/`, `config_b/`; `test_config_c.py`, `test_config_b.py`, `test_bypass.py`; Chapters 9–10 |
| FlowOps-Bench: scenarios, graders, oracles, reports | **Implemented · Tested**; 180 scenarios (121 held-out, hash-frozen); all three configurations measured on held-out (first runs): C 87.6 %, A 76.9 %, B 23.4 %; paired comparison (McNemar, bootstrap) fixed before the B/C held-out runs; pre-registered 3B vs 7B model-size check (2026-12-08): success unchanged, C vs B gap 65 points (§12.17) | `backend/app/evaluation/`; `benchmark/`; Chapter 12 §12.11 |
| Reliability and security hardening: failure matrix, payout crash points, service-guard sweep, prompt-injection corpus, import-linter contracts | **Implemented · Tested** (Phase 7) | `test_failure_matrix.py`, `test_payout_crash_points.py`, `test_guard_sweep.py`, `test_injection_corpus.py`; Chapter 13 §13.11, Chapter 14 §14.8 |
| React dashboard (16 screens, design system, phone layouts, guided forms, CSV imports, generated API types) | **Implemented · Tested** (Phase 8, rebuilt in Phase 11, payout / reset / System health screens in Phase 12, MFA / erasure / import screens in Phase 13): 50 Vitest tests, UI-contract test, real-browser tests in CI incl. the first sale and first refund on a fresh install, axe check (0 serious) | `frontend/`; `frontend/e2e/`; `backend/tests/test_ui_contract.py`; Chapter 15 |
| Master data (products, companies, contacts, customers; CSV imports) | **Implemented · Tested** (Phase 11): human-only tools through the executor, all-or-nothing imports, duplicate checks | `tools/master_data_tools.py`, `api/routes/master_data.py`; `test_master_data.py`, `first-sale.spec.ts` |
| Manual payout mode: finance pays refunds from the bank and records the UTR; production refuses the simulator | **Implemented · Tested** (Phase 12) | `gateway/manual.py`, `tools/payout_tools.py`; `test_manual_payouts.py`; Chapter 11 §11.8 |
| Email notifications (approvals, decisions, escalations, payouts due, alerts) through an email outbox | **Implemented · Tested** (Phase 12); delivery checked in CI with Mailpit | `app/notifications/`; `test_notifications.py`; Chapter 13 §13.14 |
| Forgot password by email link | **Implemented · Tested** (Phase 12) | `services/identity/password_reset.py`; `test_password_reset.py`; Chapter 14 §14.10 |
| Health checks, alerts to admins, webhook, healthchecks.io pings, System health page | **Implemented · Tested** (Phase 12) | `app/health/`; `test_health.py`; Chapter 13 §13.13 |
| Two-step sign-in (TOTP) for admins and approvers, recovery codes, admin reset | **Implemented · Tested** (Phase 13); enrolment checked in CI in a real browser | `services/identity/mfa.py`; `test_mfa.py`; Chapter 14 §14.11 |
| Encrypted off-site backup copies (S3-compatible) and restore from them | **Implemented · Tested** (Phase 13); upload, ciphertext and restore checked in CI | `deploy/offsite.sh`; Chapter 13 §13.15 |
| Data retention and erasure on request (DPDP) | **Implemented · Tested** (Phase 13) | migration 0009, `services/privacy/`; `test_retention.py`; Chapter 14 §14.12 |
| Opening balances (import of invoices open in Tally/Zoho) | **Implemented · Tested** (Phase 13) | `services/finance/opening_balances.py`; `test_opening_balances.py`; Chapter 11 §11.9 |
| Overload and outage handling | **Implemented · Tested** (Phase 11): concurrency guard, pool/statement timeouts, `Retry-After` on every 503, Caddy error handling; load-tested | `api/overload.py`, `deploy/Caddyfile`; `test_overload.py`, `scripts/load_test.py`; §13.12 |
| Docker images, docker compose, GitHub Actions CI | **Implemented · verified in CI** (Phase 9): backend, frontend and docker jobs green; the Docker path does not run on the development machine | `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`; Chapter 17 |
| Final review checks: route authorization, verifier mismatch detection, headline numbers recomputed from reports | **Implemented · Tested** (Phase 10) | `test_route_security.py`, `test_verify.py`, `test_headline_numbers.py`; `docs/reports/final-review.md` |

## 1.8 One end-to-end example

The example below uses the real seed data (Appendix A, `base_world_v1`). **Status:** Config A
runs this scenario today with the rule parser in place of the LLM, steps 2 and 4–8 included
(**Implemented · Tested**: `test_config_a.py::test_damaged_item_refund_waits_for_approval_then_completes`).
Config C does the same with the LLM in steps 1 and 3 (**Implemented · Tested**, Phase 5: `test_config_c.py::test_scenario[refund_after_approval_across_restart]`).

**Initial state.** ABC Technologies Pvt Ltd (`CUST-1001`, 30-day payment terms) bought ten
barcode scanner kits at ₹12,000 each: order `ORD-1001`, subtotal ₹1,20,000 + 18 % GST
₹21,600 = ₹1,41,600. The order was delivered on 8 October 2026. Invoice `INV-1001` was paid in
full by bank transfer `HDFC-TXN-88120` and reconciled. The benchmark's reference "today" is
20 October 2026, twelve days after delivery.

**Request** (support agent Sneha Kulkarni): "ABC Technologies says one scanner kit on ORD-1001
arrived cracked. They want their money back, not a replacement."

1. **Understand** (LLM, validated): intent `resolve_ticket`, category `damaged_item`, order
   `ORD-1001`, quantity 1, preference *refund*, negated alternative *replacement*.
2. **Resolve context** (deterministic): `ORD-1001` exists and belongs to `CUST-1001`, was
   delivered 12 days ago, and is invoiced on `INV-1001`, which is fully paid.
3. **Plan** (deterministic eligibility, LLM choice): delivered within the 30-day
   `support.return_window_days`, so both *refund* and *replacement* are eligible. The customer's
   stated preference selects *refund*. Amount: one kit, ₹12,000 + 18 % GST = **₹14,160**,
   computed by code from the order line, never by the model.
4. **Execute** `create_ticket`, then `request_refund` (₹14,160 against `INV-1001`). Each is one
   database transaction with its audit row.
5. **Policy**: `process_refund` checks the *cumulative* refunds on the invoice. ₹14,160 exceeds
   `support.refund_auto_approve_limit_inr` (₹10,000), so the executor creates an approval request
   that freezes the exact payload and its SHA-256 hash. The refund and the ticket move to
   `pending_approval`, and the run pauses in `awaiting_approval`.
6. **Approve**: finance manager Karan Malhotra approves through the approval endpoint, which
   checks his role, that he is not the requester, and that the request has not expired.
7. **Resume and execute**: the executor re-reads the approval row, recomputes the payload hash
   and calls the simulated gateway with the idempotency key `payout:RF-…`. It then commits:
   refund `processed`, a paired credit note, `INV-1001.amount_refunded = 14,160.00`, approval
   `executed`, audit rows.
8. **Verify** by reading back: refund processed, invoice amounts consistent with its status,
   ticket resolved. Only then is the run `completed`.

The safety properties are visible in the example. The model never computed ₹14,160. It could
not have approved the refund, because no approval tool exists. Retrying step 7 cannot pay twice,
because the gateway call and the database row are both keyed. An approval for ₹14,160 cannot be
reused for ₹50,000, because the payload hash would not match. Chapter 11 will trace this path
through real logs once it exists.

## 1.9 Interview questions for this chapter

1. *In two sentences, what does FlowOps AI do?* It executes Sales, Support and Finance
   requests over one shared database, using an LLM only to understand language and choose
   between options code has already made eligible. Every write goes through one guarded path
   that enforces permissions, policy, approvals and idempotency, and verifies and audits the
   result.
2. *Why not let the LLM do everything?* Because money, permissions and limits must be exact and
   reproducible, and an LLM samples probable tokens. A wrong but well-formatted refund amount is
   the most damaging failure. Code computes it, the database constrains it, and the model only
   chooses among permitted options.
3. *Why one shared database instead of one per department?* The departments act on the same
   facts. One schema with foreign keys and constraints removes the synchronization problem,
   and makes cross-department invariants (one invoice per order) enforceable in one place.
   Follow-up: *doesn't that couple the teams?* Yes. That trade-off fits a modular monolith with
   one team (ADR-0001). Chapter 16 states when splitting would be justified.
4. *What did you build, and what did you only design?* Phase 2 is built and tested: schema,
   constraints, roles, seed, API skeleton, auth and RBAC, logging. The workflows, LLM components,
   orchestration, benchmark and UI are designed and scheduled (§1.7). Saying this precisely is
   part of the answer.
5. *What would make you abandon the hybrid design?* If Config B matched Config C on task
   success *and* on unauthorized critical actions, the control layer would not be earning its
   complexity. The benchmark is designed to show exactly that, and its definitions were fixed
   before any code existed so the result cannot be tuned.
