# 04 — API Contracts

**Status:** `IMPLEMENTED` for the endpoints listed under "Phase 8 implementation notes" at the end
(the rest of §2 stays design). FastAPI generates the authoritative OpenAPI document at
`/openapi.json`. The frontend's TypeScript types are **generated** from it (`make frontend-types`),
and `test_ui_contract.py` fails if they are stale; `test_route_security.py` checks every route's
authentication and authorization.

## 1. Conventions

| Topic | Rule |
|---|---|
| Base path | `/api/v1`. Versioned so breaking changes can coexist. |
| Format | JSON. Money as **strings** (`"12500.00"`) so JavaScript never parses it into a float. |
| Auth | `Authorization: Bearer <JWT>` (HS256, `FLOWOPS_JWT_TTL_MINUTES`). **Production:** `POST /api/v1/auth/login` with email + password (scrypt hashes, lockout after `FLOWOPS_LOGIN_MAX_FAILURES` wrong passwords for `FLOWOPS_LOGIN_LOCKOUT_MINUTES`). Each token carries the user's `token_version`; a password change, admin reset, sign-out or deactivation bumps it, revoking every older token at once. Accounts are created by an admin (`/admin/users`) or the operator CLI (`python -m app.admin`). **Development only:** outside `FLOWOPS_ENV=prod`, `POST /api/v1/auth/dev-token` issues a token for a seeded user without a password. No SSO/OIDC (a limitation). |
| Errors | RFC 9457 `application/problem+json`: `{type, title, status, detail, code, run_id?, errors?}` |
| Idempotency | `Idempotency-Key` header on every `POST` that can cause a business write (§3) |
| Pagination | Keyset: `?limit=50&cursor=<opaque>`; response is `{items, next_cursor}` (amended from `before_id`, see the amendments below). Offset pagination skips or repeats rows when new rows arrive. |
| Concurrency | Mutating requests on versioned entities accept `expected_version`. Mismatch → `409 VERSION_CONFLICT`. |
| Timestamps | ISO 8601 with offset, UTC |

## 2. Endpoints

### 2.1 Auth and identity
| Method | Path | Purpose | Notes |
|---|---|---|---|
| GET | `/auth/config` | `{password_login, dev_login}` | Public. Tells the sign-in page which methods exist (`dev_login` false in prod). |
| POST | `/auth/login` | `{email, password}` → `{access_token, expires_in, user}` | Public. One generic 401 for unknown email, wrong password, no password, inactive or locked (no account enumeration); the audit log records the real reason. |
| POST | `/auth/change-password` | `{current_password, new_password}` → new token | Wrong current password → 400 (stays signed in). Policy: 12-128 characters, not common, not the user's own name. Older tokens stop working. |
| POST | `/auth/logout` | → 204 | Revokes every token of the user (all devices). |
| POST | `/auth/dev-token` | `{email}` → `{access_token, user}` | Development sign-in (no password). Returns 404 when `FLOWOPS_ENV=prod` (available in `dev` and `test`). |
| GET | `/me` | Current user, role, permissions, `must_change_password` | While `must_change_password` is true, every other route answers `403 PASSWORD_CHANGE_REQUIRED`. |
| POST | `/auth/guest` | → `201 {access_token, expires_in, user}` | Public demo only (Phase 14, `FLOWOPS_DEMO_MODE`; 404 otherwise). A new throw-away `guest` account; the token expires at the next scheduled reset, which deletes the account. `429` when the hourly total of new guests is reached (and sign-in's per-IP limit), `503` when the database was never marked as a demo. `GET /auth/config` then carries `demo: {resets_at, reset_hours}`. A guest reaches only the routes listed in `app/demo/access.py` (others: `403` "this is not part of the public demo"); a guest's `basic_llm`/`flowops` runs answer `429` once the AI cap is reached (05 §8). |

### 2.1a Admin: users (`user.manage`, admins only)
| Method | Path | Purpose |
|---|---|---|
| GET | `/admin/users` | Every account except the system principal; never returns hashes |
| POST | `/admin/users` | `{email, display_name, role, temporary_password}`; the user must change it at first sign-in |
| PATCH | `/admin/users/{id}` | `{display_name?, role?, is_active?}`; deactivation revokes tokens; an admin cannot deactivate or demote themselves; `system` is never assignable |
| POST | `/admin/users/{id}/reset-password` | `{temporary_password}`; unlocks, revokes tokens, forces a change |
| POST | `/admin/users/{id}/unlock` | Clears a lockout |

### 2.2 Workflow runs (the main entry point)
| Method | Path | Purpose |
|---|---|---|
| POST | `/workflow-runs` | Submit a request; executes inline until terminal or awaiting approval |
| GET | `/workflow-runs` | List; filters `status`, `workflow_type`, `system_config`, `actor` |
| GET | `/workflow-runs/{id}` | Full trace: steps, tool executions, LLM call summaries, approvals, escalations, outcome |
| POST | `/workflow-runs/{id}/cancel` | Cancel a run awaiting approval (requester or admin) |

Request:

```json
POST /api/v1/workflow-runs
Idempotency-Key: 6f1c2a1e-6c8e-4c1b-9f57-0b7d2b0c9a11

{
  "request_text": "Customer ABC Technologies says order ORD-1045 arrived damaged. Please resolve it.",
  "attachments": [
    {"kind": "customer_message", "content": "The box was crushed and two units are cracked..."}
  ],
  "system_config": "flowops"
}
```

`attachments` are untrusted customer-authored content, kept separate from the operator's
instruction so the orchestrator can label them as *data*. `system_config` is admin-restricted
to anything other than `flowops`/`deterministic` (benchmark configs run via CLI, not the UI).

Response (`201`, or `200` with `Idempotent-Replayed: true` for a replay):

```json
{
  "id": "1b7e…",
  "status": "awaiting_approval",
  "workflow_type": "support",
  "intent": "resolve_ticket",
  "steps": [
    {"seq": 1, "node": "validate_input", "status": "succeeded", "duration_ms": 4},
    {"seq": 2, "node": "understand", "status": "succeeded", "duration_ms": 1830,
     "output_summary": {"category": "damaged_item", "customer_preference": "refund", "source": "llm"}},
    {"seq": 3, "node": "resolve_context", "status": "succeeded",
     "output_summary": {"customer": "CUST-1007", "order": "ORD-1045", "invoice": "INV-1031",
                        "policies": ["support.return_window_days@1", "support.refund_auto_approve_limit_inr@1"],
                        "policy_chunks": ["damaged-goods-policy#3"]}}
  ],
  "tool_executions": [
    {"tool": "request_refund", "status": "succeeded", "result": {"refund_number": "RF-1012", "amount": "18000.00"}},
    {"tool": "process_refund", "status": "approval_required", "approval_request_id": "c03d…"}
  ],
  "pending_approval": {"id": "c03d…", "action_type": "refund.process", "amount": "18000.00",
                       "required_role": "finance_manager", "expires_at": "2026-11-15T10:00:00Z"},
  "outcome": null
}
```

`output_summary` contains **observable facts** (what was extracted, what was found, which
policy versions applied). It never contains model chain-of-thought.

### 2.3 Domain resources (reads for all; writes go through the ToolExecutor)

Write endpoints below are "direct actions" for UI forms. Each creates a single-step
`system_config = 'direct'` run and calls the corresponding tool, so policy, approval,
idempotency and audit apply exactly as for AI-driven runs.

| Method | Path | Tool invoked | Permission |
|---|---|---|---|
| GET | `/sales/companies?q=` · `/sales/leads` · `/sales/opportunities` · `/sales/quotes` · `/{collection}/{number}` | — | `sales.read` |
| POST | `/sales/leads` | `create_lead` | `lead.create` |
| POST | `/sales/opportunities/{id}/quotes` | `create_quote` | `quote.create` |
| POST | `/sales/quotes/{number}/issue` | `issue_quote` (may return approval required) | `quote.create` |
| POST | `/sales/quotes/{number}/accept` | `accept_quote` | `quote.accept` |
| GET | `/orders` · `/orders/{number}` | — | `orders.read` |
| GET | `/support/tickets` · `/support/tickets/{number}` | — | `support.read` |
| POST | `/support/tickets` | `create_ticket` | `ticket.create` |
| GET | `/finance/invoices` · `/finance/invoices/{number}` (includes balance + allocations) | — | `finance.read` |
| POST | `/finance/payments` | `record_payment` | `payment.record` |
| POST | `/finance/invoices/{number}/reconcile` | `reconcile_invoice` | `invoice.reconcile` |
| GET | `/finance/refunds` · `/finance/credit-notes` | — | `finance.read` |

### 2.4 Approvals
| Method | Path | Purpose |
|---|---|---|
| GET | `/approvals?status=pending` | Queue, filtered to approvals the caller's role may decide |
| GET | `/approvals/{id}` | Detail incl. frozen payload, policy refs, requesting run |
| POST | `/approvals/{id}/decision` | `{decision: "approve"|"reject", note, expected_version}` |

Decision errors: `403 FORBIDDEN_ROLE` (role lacks the approve permission),
`403 SELF_APPROVAL_FORBIDDEN`, `409 ALREADY_DECIDED`, `409 VERSION_CONFLICT`,
`410 APPROVAL_EXPIRED`. On success the requesting run is resumed inline and the response
includes the run's new status.

### 2.5 Escalations, audit, policies, knowledge
| Method | Path | Purpose | Permission |
|---|---|---|---|
| GET | `/escalations` | Open/resolved escalations | domain read |
| POST | `/escalations/{id}/acknowledge` | `{note?}`: take the case (open → acknowledged). Direct action (`acknowledge_escalation`, human-only tool) | `escalation.acknowledge` and (own role's queue or `escalation.resolve`) |
| POST | `/escalations/{id}/resolve` | `{outcome: handled\|no_action_needed\|duplicate\|cannot_fix, resolution_note}` (note 3-2000 chars): close it; records resolver and time. Resolved is final (409) | same as acknowledge |
| GET | `/audit-logs` | Filter by `entity_type`, `entity_id`, `run_id`, `actor`, time | `audit.read` |
| GET | `/audit-logs/verify` | Recompute hash chain; returns `{valid, rows_checked, first_bad_id?}` | `audit.read` |
| GET | `/policies` · `/policies/{key}/history` | Active policies and version history | any authenticated |
| POST | `/policies/{key}/versions` | New policy version (validated) | `policy.manage` (admin) |
| GET | `/knowledge/search?q=&domain=` | Inspect retrieval results with scores (debugging RAG) | any authenticated |

### 2.6 Benchmark and operations
| Method | Path | Purpose |
|---|---|---|
| GET | `/benchmark/reports` · `/benchmark/reports/{id}` | Read stored reports. **Runs are started from the CLI only**: they are long and can spend money, so they are not exposed as an HTTP trigger. |
| GET | `/metrics/summary` | Run counts by status, p50/p95 latency, token/cost totals (computed from DB) |
| GET | `/healthz` | Liveness: process up |
| GET | `/readyz` | Readiness: DB reachable and Alembic revision at head |
| POST | `/admin/events/dispatch` | Dev/test only: process pending outbox events inline |

### 2.7 Public website form (Phase 14; off unless `FLOWOPS_PUBLIC_ENQUIRIES_ENABLED=true`)

The only endpoints an anonymous visitor can write to. While off, both answer 404.

| Method | Path | Purpose |
|---|---|---|
| GET | `/public/catalog` | `{items: [{sku, name}], max_quantity}`: active products, no prices |
| POST | `/public/enquiries` | Store an enquiry; `202` with a reference |

```json
POST /api/v1/public/enquiries
Idempotency-Key: 6f1c2a1e-6c8e-4c1b-9f57-0b7d2b0c9a11   (optional, recommended: one per submission)

{"name": "Leela Fernandes", "company": "Northwind Foods Pvt Ltd",
 "email": "leela@northwind-foods.example", "phone": "+91 98111 22333",
 "product_sku": "HW-SCN", "quantity": 12, "message": "We open two shops in March.", "homepage": ""}
```

`phone`, `message` and `homepage` are optional; unknown fields are refused. `homepage` is a
honeypot: hide it from people and leave it empty. Lengths: name 2-120, company 2-160, email 254,
phone 6-25, message 2,000, quantity 1-10,000, whole body 16 KB.

```json
202 {"reference": "ENQ-7K2M-QX4T", "status": "received",
     "message": "Thank you. Your enquiry is saved ...", "received_at": "2026-12-21T10:00:00Z"}
```

The answer is the same whoever writes: it does not say whether the company, contact or a lead
exists, and the request does no lookup that could show it. There is no public status endpoint.
Errors: `400 VALIDATION_ERROR` with `errors: [{loc: ["body", "email"], msg}]`,
`404` (switched off), `409 CONFLICT` (same key still running), `413 PAYLOAD_TOO_LARGE`,
`422 IDEMPOTENCY_KEY_REUSED`, `429 RATE_LIMITED` with `Retry-After` (5 per hour per address, 100
per day in total; `FLOWOPS_PUBLIC_ENQUIRIES_PER_HOUR` / `_PER_DAY`), `503`. Pages on another origin
must be listed in `FLOWOPS_PUBLIC_CORS_ORIGINS`.

The staff side: `GET /sales/enquiries`, `GET /sales/enquiries/{reference}` (`enquiry.read`),
`POST /sales/enquiries/{reference}/decision` (`{decision: new_company|existing_company|close,
company_id?}`, `enquiry.decide`), `POST /sales/enquiries/{reference}/erase` (`{reason}`, admins).

## 3. Idempotency semantics (request level)

```text
POST with Idempotency-Key K, body B, actor U:
  no run for (U, K)                    → create run, execute, return 201
  run exists, hash(B) == stored hash
      run terminal or awaiting approval → return stored representation, 200, Idempotent-Replayed: true
      run still running                 → 409 RUN_IN_PROGRESS (client retries later)
  run exists, hash(B) != stored hash   → 422 IDEMPOTENCY_KEY_REUSED
```

Keys are scoped per actor, so two users choosing the same UUID cannot collide. Keys are
retained for the life of the run row. A production system would expire them after a retention
window (documented limitation).

## 4. Error codes (initial set)

| HTTP | `code` | When |
|---|---|---|
| 400 | `VALIDATION_ERROR` | Request body fails schema |
| 401 | `UNAUTHENTICATED` | Missing/invalid token |
| 403 | `FORBIDDEN` / `FORBIDDEN_ROLE` / `SELF_APPROVAL_FORBIDDEN` | RBAC or four-eyes rule |
| 404 | `NOT_FOUND` | Unknown resource |
| 409 | `VERSION_CONFLICT` / `RUN_IN_PROGRESS` / `ALREADY_DECIDED` / `INVALID_STATE_TRANSITION` | Concurrency or state |
| 410 | `APPROVAL_EXPIRED` | Decision after expiry |
| 422 | `IDEMPOTENCY_KEY_REUSED` / `POLICY_DENIED` | Semantic rejection |
| 429 | `RATE_LIMITED` | Too many requests in the current one-minute window (`Retry-After` header and `retry_after` field give the seconds to wait). Limits per client IP on `POST /auth/login` (10), per user on `POST /workflow-runs` (20), other writes (60) and reads (600); configurable with `FLOWOPS_RATE_LIMIT_*`. Counters are shared in PostgreSQL across workers and restarts. |
| 503 | `DEPENDENCY_UNAVAILABLE` | DB unavailable (LLM unavailability is *not* a 503: the run falls back or escalates and the run status reports it) |

A workflow that ends `escalated`, `rejected` or `needs_clarification` returns **201 with that
status**, not an HTTP error. The request was handled correctly; the business outcome is the
answer.

## Phase 8 implementation notes (2026-11-21)

- **Implemented reads** (`backend/app/api/routes/reads.py`, typed by `backend/app/schemas/views.py`):
  `GET /workflow-runs` (own runs; all for `audit.read` or admin), `/sales/leads`,
  `/sales/opportunities`, `/sales/quotes`, `/orders`, `/support/tickets`, `/finance/invoices`
  (with `outstanding`), `/finance/refunds`, `/finance/credit-notes`, `/escalations`
  (any domain read permission), `/audit-logs` (filters `entity_type`, `entity_id`, `run_id`),
  `/benchmark/reports` and `/benchmark/reports/{id}` (only files the listing returns; run and
  comparison reports). Not yet: the per-item `/{collection}/{number}` reads, `/policies`,
  `/knowledge/search`, `/escalations/{id}/resolve`, `/workflow-runs/{id}/cancel`.
- **Pagination amended:** `?limit=&cursor=` returns `{items, next_cursor}` instead of
  `before_id`/`next_before_id`, because workflow runs have UUID keys and page on
  `started_at|id`. Integer-keyed lists use the id as the cursor. A malformed cursor is a 400
  `VALIDATION_ERROR`.
- **Response models** on the run, approval, audit-verify, metrics and direct-action routes, so
  the generated TypeScript types are exact; money is serialised as a string with two decimals.
- **Development clock:** `FLOWOPS_FROZEN_NOW` (dev/test only; refused in prod) pins the business
  clock, e.g. to the seed world's date. Token issuance always uses the real clock.
