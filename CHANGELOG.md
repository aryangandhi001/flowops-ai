# Changelog

All notable changes to FlowOps AI. Versions follow [Semantic Versioning](https://semver.org/).
The newest entry must match `backend/app/__init__.py`, `pyproject.toml` and
`frontend/package.json` (`backend/tests/test_version.py`). Each release is tagged `vX.Y.Z`;
RUNBOOK §7 rolls back to the previous tag.

## [1.2.0] — 2026-11-28 (Phase 13)

Approvers sign in with a second factor, backups leave the server encrypted, personal data has a
lifetime, and a business can bring its open invoices along.

### Added
- **Two-step sign-in (MFA)** with an authenticator app, required for admins, finance managers and
  sales managers (optional for everyone else): QR set-up, ten one-time recovery codes, code step
  at sign-in, admin "Reset two-step", server command `app.admin reset-mfa`. The secret is derived
  from `FLOWOPS_MFA_KEY` and a per-enrolment nonce, never stored; codes cannot be replayed and
  wrong codes count towards the lockout.
- **Encrypted off-site backup copies** to any S3-compatible storage (AWS S3, Backblaze B2,
  Cloudflare R2, Wasabi): a new `offsite` service encrypts each new backup on the server
  (`FLOWOPS_OFFSITE_PASSPHRASE`), uploads, verifies and prunes it; System health alerts on a late
  or failed copy; `restore.sh --from-offsite` restores from it.
- **Data retention and erasure** (DPDP Act 2023): every night, free text older than a year (typed
  requests, tool arguments and results, model outputs) and email bodies older than 90 days are
  cleared; business records and the audit trail are kept. Admins can **erase a contact's personal
  data** on request (name, email and phone replaced everywhere FlowOps holds free text; audited).
- **Opening balances**: Finance › Invoices › Import open invoices brings in invoices still unpaid
  in Tally/Zoho for the amount left to collect; payments match them, including by the accounting
  software's number in a memo.

### Changed
- Migrations 0008-0010 (MFA columns and recovery codes; `contacts.erased_at` and the retention and
  erasure functions; invoice `kind` and `external_number`, `order_id` nullable for opening
  balances).
- New audit rows mask contact names (emails and phones already were).
- `install.sh` adds secrets that a new release needs to an existing `deploy/.env` (never changes
  values already set). RUNBOOK sections 15-18.
- Admin pages (Users, System health, Audit log, Benchmark) load on demand: smaller first load.

### Fixed
- A new approver account could neither change its temporary password nor set up MFA (each gate
  refused the other's route); found by the fresh-install browser test before release.

### Upgrade notes
- Run `./deploy/install.sh` after checking out v1.2.0 (adds `FLOWOPS_MFA_KEY`, without which the
  API does not start, and `FLOWOPS_OFFSITE_PASSPHRASE`). Admins, finance managers and sales
  managers set up MFA at their next sign-in.

### Benchmark
- Declared before coding (`heldout_declarations.md`, 2026-11-28). `bench-validate` 179/180
  (SAL-040 as disclosed) and Config A dev 59/59 after the steps that could touch it. No held-out
  number changes.

## [1.1.0] — 2026-11-28 (Phase 12)

Refunds move real money, people are told what needs them, and the server reports its own health.

### Added
- **Manual payout mode** (production default; the API refuses the simulated gateway in
  production): an approved refund waits under Finance > Refunds > Payout due until finance pays it
  from the bank and records the UTR, which completes the refund, issues the paired credit note,
  updates the invoice and resolves the customer's ticket. The drawer shows how the customer paid.
  One UTR settles one refund; finance managers can correct a mistyped UTR (audited). An approved
  refund unpaid after `FLOWOPS_PAYOUT_OVERDUE_HOURS` raises one escalation.
- **Fulfilment**: sales managers, support agents and admins mark orders shipped and delivered
  (with the real delivery date), so orders sold in FlowOps can be refunded or replaced. Before,
  no production path could deliver an order.
- **Email notifications** (SMTP): approvers, the requester of a decision, escalation queues and
  finance (payouts due); each email once, retried, listed on System health if undeliverable.
- **Forgot password by email**: one-time links valid for 30 minutes; enumeration-safe; limited
  per IP and per account; sessions revoked and lockout cleared on use.
- **System health and alerts**: worker heartbeat, backup result (recorded by the backup job),
  outbox, email, overdue payouts and disk checks every minute; admins emailed on failure and
  recovery, optional Slack-compatible webhook, healthchecks.io pings (server alive, each backup);
  Admin > System health page.
- Fresh-install acceptance test now covers the first refund (deliver, ticket, refund, payout due,
  UTR) and a password reset read from a mail catcher (Mailpit) in CI.

### Changed
- Migrations 0005-0007 (`refund_payouts`, `notifications`, `password_reset_tokens`,
  `system_heartbeats`, `system_alerts`; escalation reason `payout_overdue`).
- New permission `order.fulfil`; RUNBOOK sections 11-14 (payouts, email, alerts, forgot password).

### Fixed
- `deploy/backup.sh`: when called as `backup_now || ...` (the nightly loop), `sh` ignores `set -e`
  inside the function, so a failed `pg_dump` carried on and renamed the partial file as a
  finished backup. Each step now stops the backup explicitly, and the failure is recorded.

### Benchmark
- Declared before coding (`heldout_declarations.md`, 2026-11-22). The harness keeps the simulated
  gateway; `bench-validate` 179/180 (SAL-040 as disclosed) and Config A dev 59/59 after each step.
  No held-out number changes.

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
