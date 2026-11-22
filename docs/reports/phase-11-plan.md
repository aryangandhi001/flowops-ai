# Phase 11: make FlowOps usable by a real business and professional to look at

## Context

PR #2 was merged on 2026-11-22. At 09:50 the owner said the UI isn't attractive or professional, then asked for every remaining gap. The audit (`docs/reports/production-gaps-2026-11-22.md`, branch `phase-11-production-gaps`) found three blockers:

- **P1:** a production install (`seed --policies-only`) can't create products or customers. So no quote, order or invoice is possible; `Product(` is only constructed in `app/seed/`.
- **P2:** payouts are simulated. That's Phase 12.
- **P3:** the UI looks like a debug tool: 74 lines of CSS, 0 media queries, 0 focus styles, raw `null`/`[]` dumps, US dates.

Owner decisions:
- P6: guided forms first, no LLM.
- P4: tax invoices come from the accounting software, so FlowOps adds no GST fields.
- Visual direction: **dark navy sidebar with icons and grouped nav, light work area**.
- Scope: **P1 + P3 + P6 forms + P8/P9 quick fixes**.

**Done means:** on a fresh production install, an admin imports the catalog and customers. A sales rep then takes a sale from lead to invoice entirely through guided forms. Every screen passes a professional-SaaS visual bar on desktop and phone, and the screenshots use realistic data.

## Step 1: Quick fixes (P8, P9)
- `.github/dependabot.yml`: pip (uv), npm, github-actions and docker, weekly.
- A new CI job `security`: `pip-audit` on `uv export --no-dev`, `npm audit --omit=dev --audit-level=high`, and Trivy on both images (fails on HIGH/CRITICAL that have a fix).
- The version comes from `pyproject.toml`. Show it in `/healthz` (`{"status":"ok","version":...}`) and in the UI user menu. Add `CHANGELOG.md` with a 1.0.0 entry.
- RUNBOOK §7: the rollback uses release tags. The `v1.0.0` tag is created when this phase merges (pushing it needs the owner's OK).

## Step 2: Master data backend (P1)
Pattern to reuse: the human-only tools in `app/tools/escalation_tools.py`, registered via `HUMAN_ONLY_TOOLS` in `app/tools/catalog.py`. These run through the full ToolExecutor (authorization, idempotency, hash-chained audit, postcondition verification). Being human-only, they stay out of `default_registry`, so Config B's prompt and every benchmarked behaviour are unchanged.
- **Permissions** (`app/core/security.py`):
  - `catalog.manage`: sales_manager, admin.
  - `customer.manage` (companies, contacts, creating customers): sales_rep, sales_manager, finance_analyst, finance_manager, admin.
  - `customer.credit` (payment terms, credit hold): finance_manager, admin.
  - Tests cover each role's allow/deny.
- **New human-only tools:**
  - `create_product`, `update_product` (name, price, physical, active; the SKU is immutable).
  - `create_company` and `update_company` (normalized-name and domain duplicate checks; the trigram near-duplicate check is reused from `services/sales/leads.py`).
  - `create_contact`, `update_contact`, `create_customer`, `update_customer_terms`.
  - Logic goes in new services `services/catalog/products.py` and `services/sales/accounts.py`.
  - A test proves a price change doesn't touch existing quotes or orders (lines snapshot `unit_price`).
- **SKU format:** relax `^[A-Z]{2}-[A-Z]{3}$` in `lead_tools.py` and `quote_tools.py` to `^[A-Z0-9][A-Z0-9._-]{1,39}$`, matching `products.sku String(40)`. B's prompt doesn't change: `config_b/driver.py:_kind` renders types only. Declare this in `benchmark/reports/heldout_declarations.md` as a post-benchmark product change. Re-run `make bench-validate` (expect 179/180, SAL-040 as disclosed) and A on dev (expect 59/59).
- **Endpoints:**
  - Direct actions in `api/routes/actions.py` (same `_act` pattern) for the tools above.
  - Reads in `reads.py`:
    - `GET /catalog/products?q=&active=`
    - `GET /companies?q=`
    - `GET /companies/{id}`: contacts, customer, recent orders, invoices, tickets
    - `GET /customers?q=`
  - Search is ILIKE on number, name and SKU, plus trigram on company names. Keyset pagination stays.
- **CSV import:**
  - Endpoints: `POST /imports/{products|companies|customers}/preview` and `POST /imports/{kind}`.
  - The body is JSON `{csv: "..."}` parsed with Python's `csv` module, within Caddy's 1 MB limit. This needs no multipart dependency.
  - Preview returns a verdict per row with errors.
  - Commit is all-or-nothing in one transaction, as one direct run with one tool execution per row. It is idempotent by key, and each row is audited.
  - Templates are downloadable from the UI.
- **Readability for the UI:**
  - `ApprovalView` gains `requested_by_name`, `decided_by_name` and `subject` (e.g. "Refund RF-1003 · INV-1004 · Orion Logistics").
  - `RunSummary` gains `subject`.
  - `MetricsSummary` gains `runs_by_day` (14 days, by status).
- No schema change expected. If one is needed, it goes in `0005_*`. Regenerate `frontend/openapi.json` and the types (`make frontend-types`).

## Step 3: Guided sales flow (P6)
- New direct-action routes for the existing workflow tools: `qualify_lead`, `create_opportunity`, `create_quote`, `issue_quote` and `generate_invoice`. Today these are reachable only through free text.
- The UI puts the pipeline actions where you are looking:
  - lead drawer: Qualify → Create opportunity
  - opportunity: New quote, with product picker lines and live totals
  - quote: Issue → Accept
  - order: Generate invoice
- Pickers (a searchable combobox) for products, companies/customers, invoices and orders, instead of typing `CUST-1001`.
- Free text moves to a secondary "Describe it" tab. Its known limit goes in the docs: the rule parser only knows the demo catalog's keywords (`config_a/parser.py PRODUCT_KEYWORDS`).

## Step 4: Design system and shell (P3)
- **Dependencies:**
  - `lucide-react` (icons, tree-shaken).
  - `@fontsource-variable/inter`, self-hosted, so the strict CSP `font-src 'self'` holds.
  - No CSS framework. Styles split into `styles/tokens.css` (colour, space, radius, shadow and type scale), `base.css` and `components.css`.
- **Components** in `src/components/`:
  - `AppShell`: navy sidebar grouped Work / Business / Admin, with icons and live counts for approvals and escalations. It becomes an icon rail below 1200 px and a drawer below 768 px. The top bar has the page title, a global search (customers, orders, invoices, tickets, quotes) and a "+ New" menu.
  - Page building blocks: `PageHeader`, `Card`, `StatCard` (value, label, icon, delta), `StatusPill` (human labels, consistent colours), `Button` variants, `Field`/`Input`/`Select`/`Combobox`.
  - `DataTable`: replaces `CursorTable`, keeping its keyset logic. Adds search, filters, sticky header, row click to a drawer, skeleton loading, and an empty state with an icon and a call to action.
  - Overlays: `Drawer` and `Dialog` (focus trap, Esc), `Toast`.
  - Display helpers: `Timeline`, `KeyValue`, an SVG `BarChart`.
  - Formatting: `Money` (already en-IN, kept); `When` changes to en-IN, Asia/Kolkata, relative time with the exact time on hover.
- **Accessibility:** a skip link, a visible focus ring, AA contrast, ARIA for tabs, dialogs and nav.

## Step 5: Rebuild every view (P3)
- **Sign-in:** a branded split layout.
- **Overview:** KPI row, runs over 14 days, "Waiting for you" (the role's approvals and escalations), and recent runs with readable subjects.
- **Tasks:** guided action cards and forms.
- **Run detail:** a vertical timeline with icons and a plain-language summary per step. Raw data folds under "Technical details".
- **Approvals:** cards showing the amount, customer, policy reason and requester's name. Approve or reject with a note and a confirmation.
- **Business views:** Sales, Support and Finance get tables plus detail drawers. New Catalog view: products, an add/edit drawer and CSV import. New Customers view: a list and a company page with contacts, terms, orders, invoices and tickets.
- **Admin views:** Escalations, Audit (a chain-status banner), Benchmark (charts), Users, Account.
- **Phones:** below 768 px, key tables become stacked cards.

## Step 5b: Resilience and error experience (added 2026-11-22 10:06:54 at the owner's request: "when site is overloaded gives error and do not work properly, 404, 403 etc")
- **Overload behaviour (server):**
  - uvicorn `--limit-concurrency` (an excess request gets a fast 503, not a hang)
  - PostgreSQL `statement_timeout` plus a short pool `pool_timeout` (an exhausted pool returns a typed 503 `DEPENDENCY_UNAVAILABLE` with `Retry-After`)
  - existing rate limits (429 + `Retry-After`)
  - Caddy `handle_errors`: when the API is down or restarting, `/api/*` returns problem+json 503 with `Retry-After`, and pages get a branded "back in a moment" page instead of a blank 502
- **Load test (P12):** a k6 (or locust) profile against the local production stack. It records capacity (requests/s and p95 at N users) and checks that overload produces only 429/503 with `Retry-After`: no 500s, no timeouts past the limit. The numbers go in RUNBOOK.
- **Dashboard:**
  - One error model mapping each status to a friendly state:
    - 400: field errors next to the inputs
    - 401: "session expired", back to sign-in with a note
    - 403: a "you don't have access" page or inline message
    - 404: a not-found page for unknown routes and missing records
    - 409: "changed by someone else, reload"
    - 429: "too many requests, retrying in N s", honouring `Retry-After`
    - 500: "something went wrong" with the request ID for support
    - 502/503/504 or network failure: "service temporarily unavailable" with a retry
  - An offline banner and a React error boundary (no white screen).
  - Retries: GETs retry on network/5xx/429 with backoff (honouring `Retry-After`), never on 4xx. Writes are never retried automatically.
  - **Idempotency per submission:** today `client.ts` makes a new `Idempotency-Key` for every request. It becomes one key per form submission, reused if the user retries, so a double-click or a retry after a timeout can't write twice.
- **Tests:**
  - Vitest: the error mapping and retry rules
  - Playwright: 404 route, 403 page, API stopped → maintenance page, 429 retry message
  - backend: pool exhaustion → 503

## Step 6: Demo data, screenshots, browser tests
- `scripts/demo_activity.py` runs about 30 representative requests on the demo seed: Config A (deterministic, no model) plus direct actions. This produces realistic runs, approvals, escalations and tickets.
- Playwright `e2e/screens.spec.ts` captures every view at 1360×860 and 390×844 into `docs/screenshots/` (replacing the old ones). I review each screenshot against the quality bar before calling it done.
- `@axe-core/playwright` (dev dependency): 0 serious or critical violations on the main views.
- New production-stack e2e, the P1 acceptance test, on a policies-only install:
  1. admin imports products and customers
  2. a rep creates a lead, qualifies it, creates an opportunity, quotes, issues and accepts
  3. finance generates the invoice and records a payment
- Plus the mobile navigation.

## Step 7: Docs
- RUNBOOK "First day": create users → import catalog → import customers.
- README screenshots.
- Handbook: Ch. 15 (dashboard) rewritten, Start-here and Ch. 17 updated, then rebuilt and copied to `~/Downloads/FlowOps-Handbook`.
- The gap report's status column.
- PROGRESS/DEVLOG after every step.

## Out of scope (Phase 12+)
P2 manual payout mode (UTR entry), P5 email notifications, P7 monitoring and alerts, P4 invoice import from the accounting software, and P10-P13.

## Verification
- `make check` (ruff, mypy --strict, pytest, import contracts) and `make frontend-check` (tsc, Vitest, build). Vitest covers `DataTable`, `Combobox`, `When`/`Money` formats and the guided forms. `test_ui_contract.py` is extended to `api.patch`/`put`/`delete` calls.
- Backend tests for every new tool and endpoint: role matrix, validation, duplicates, audit chain verified, price snapshot, import preview errors, all-or-nothing commit, idempotent replay, search.
- `make bench-validate` stays 179/180 and A dev stays 59/59 after the SKU change, with the declaration written first.
- CI: all 5 existing jobs plus `security` green. Playwright on the prod stack includes the fresh-install sale and the axe check.
- The screenshots are looked at, desktop and phone, with realistic data.

## Working rules
- One commit per step on `phase-11-production-gaps`, with PROGRESS/DEVLOG updated each time.
- A PR to `main` at the end; the owner merges.
- ORION is idle (cores 4-7 free since 04:48). I'll still message it before anything long or hot.
