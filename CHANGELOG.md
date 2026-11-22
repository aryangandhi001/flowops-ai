# Changelog

All notable changes to FlowOps AI. Versions follow [Semantic Versioning](https://semver.org/).
The newest entry must match `backend/app/__init__.py`, `pyproject.toml` and
`frontend/package.json` (`backend/tests/test_version.py`). Each release is tagged `vX.Y.Z`;
RUNBOOK §7 rolls back to the previous tag.

## [1.0.0] — 2026-11-22 (Phase 11)

First release meant for a real business. Tagged `v1.0.0` on `main` when Phase 11 (PR #3) was
merged. Known limits of this release: refunds pay into a simulated gateway (manual payout mode
is next), no email notifications, no alerting beyond `/healthz` and the logs.

### Added
- Version reporting: `/healthz` and `/api/v1/auth/config` return the release version; the
  dashboard shows it in the user menu.
- Dependency and image scanning: Dependabot (Python, npm, GitHub Actions, Docker) and a `security`
  CI job (`pip-audit`, `npm audit`, Trivy).
- Master data: products, companies, contacts and customers created and edited in the dashboard
  (human-only tools through the executor); CSV imports of a price list and a customer list, checked
  row by row and applied all or nothing; global search.
- Guided forms for the whole sale: lead → qualify → opportunity → quote from the catalog → issue →
  accept → invoice → payment (pre-filled from the invoice); free text is secondary.
- A rebuilt dashboard: design system (Inter self-hosted, lucide icons), navy sidebar, 15 screens,
  phone layouts, readable run timeline and audit log (names and business numbers), en-IN formats,
  404/403 pages, an accessibility check (axe) in the browser tests.
- Overload and outage handling: a concurrency guard per API worker, database pool and statement
  timeouts, `Retry-After` on every 503, Caddy answers a stopped API with a typed 503 and a branded
  page; the dashboard says "busy" or "restarting" and keeps a signed-in user signed in.
- `scripts/load_test.py` and RUNBOOK §10 "Capacity and overload" (measured numbers); RUNBOOK
  "First day" (users, catalog, customers, first sale).
- Browser test of the first sale on a fresh install, in CI on every change.

### Changed
- SKUs accept real-world formats (`^[A-Z0-9][A-Z0-9._-]{1,39}$`, was `XX-XXX`; declared in
  `benchmark/reports/heldout_declarations.md`, benchmark checks unchanged).
- One idempotency key per form submission (a retried submission is recognised), instead of one
  per request.
- RUNBOOK §7: upgrades and rollbacks by release tag.

### Fixed
- An exhausted database pool or a failing rate-limit store answered 500; now a typed 503.
- After "Score and qualify" the lead drawer closed, hiding "Create opportunity".
- A restart while signed in showed the sign-in form.

### Earlier (before versioning)
- Phases 1-10 (2026-11-12 to 2026-11-21): data model, tools and ToolExecutor, policy engine,
  approvals, hash-chained audit, outbox, Configs A/B/C, FlowOps-Bench and the held-out comparison,
  hardening, dashboard, Docker/CI, final review.
- Production-readiness pass (2026-11-22, PR #2): password sign-in, rate limits, the `deploy/`
  production stack (HTTPS, backups, restore), escalation resolution, browser tests.
