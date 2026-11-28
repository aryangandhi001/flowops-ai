# Production-readiness gap audit — 2026-11-22

Requested by the owner at 09:50 after PR #2 was merged ("website and UI isnt looking like attractive
and professional yet ..." and "see if you get any other gap or weakness which needs to fix before
prod ready status"). This audit corrects the earlier claim that the project was "deployment-ready".
That claim held for infrastructure (HTTPS, auth, backups, CI). It did not hold for a business using
the product day to day.

Each finding was checked against the code on `main` at `f9369f2`.

## Status after Phase 13 (2026-11-28, branch `phase-13-mfa-offsite-retention`, release 1.2.0)

| # | Status | Where it was fixed and how it is checked |
|---|---|---|
| P1 | **Fixed** (opening balances added in Phase 13: CSV import of invoices still open in Tally/Zoho, `0becbd5`) | Products, companies, contacts, customers as human-only tools; CSV imports, all or nothing (`1c057d2`). CI's production job runs the first sale on a fresh install in a real browser: imports, lead → paid invoice (`first-sale.spec.ts`, `cf5fb7e`) |
| P2 | **Fixed** (Phase 12): manual payout mode; a production server refuses the simulator | `ManualPayoutGateway`, `record_refund_payout` (UTR checked, unique, amount must match), audited correction, overdue escalation (`bd7ce1f`); payout UI and order fulfilment buttons (`f5109c6`); `test_manual_payouts.py`; the fresh-install browser test pays the first refund in CI |
| P3 | **Fixed** | Design system, every view rebuilt, phone layouts, en-IN formats, readable timeline and audit (`c0297b0`); axe 0 serious/critical; 31 screenshots on realistic data (`406ede6`) |
| P4 | Decided: invoices come from the accounting software; import/sync is later work | — |
| P5 | **Fixed** (Phase 12): email for approvals requested and decided, escalations, payouts due, alerts; forgot password by email link | `app/notifications/` (`d026ab2`), `password_reset.py` (`82a500f`); `test_notifications.py`, `test_password_reset.py`; CI reads the refund email and the reset link from Mailpit |
| P6 | **Fixed** by guided forms for every step of the sale, pickers instead of typed numbers; free text secondary (`c0297b0`) | `first-sale.spec.ts` uses forms only |
| P7 | **Fixed** (Phase 12): heartbeats, checks every minute, alerts to admins (once, repeat 6 h, resolved), optional webhook, healthchecks.io pings for the server and the backup, Admin > System health | `app/health/`, `backup.sh` (`82a500f`); `test_health.py`; CI checks the backup's heartbeat. API 5xx rates are in the JSON logs and `/metrics/summary`, not alerted |
| P8 | **Fixed** (the `v1.0.0` tag is created when this phase merges, with the owner's OK) | Version 1.0.0 in `/healthz` and the user menu, CHANGELOG, tag-based upgrade and rollback in RUNBOOK §7 (`de82eda`) |
| P9 | **Fixed** | Dependabot; CI job `security`: pip-audit, npm audit, Trivy on both images (`de82eda`) |
| P10 | **Fixed** (Phase 13): nightly retention (free text 1 year, email bodies 90 days; business records and audit kept 8 years), erasure of a contact on request, contact names masked in new audit rows | migration 0009, `services/privacy/`, `test_retention.py` (incl. a meta-test classifying every text column) (`8b39bc7`) |
| P11 | **Fixed** (Phase 13): TOTP MFA required for admins, finance managers and sales managers; recovery codes; admin and CLI reset | `services/identity/mfa.py`, `test_mfa.py`; CI enrols the admin and a finance manager on the production stack (`d22c21b`, `2aee122`, `20e7b66`) |
| P13 | **Partly fixed** (Phase 13): encrypted off-site copies to S3-compatible storage with alerts and a restore drill from them in CI; still one server (no HA) by decision | `deploy/offsite.sh`, `restore.sh --from-offsite` (`0920d38`, `f02bc47`) |
| P12 | **Partly fixed**: load test, statement timeout and pool timeout with numbers in RUNBOOK §10; workflow runs still execute inside the HTTP request | `5d4ff14` |
| P14 | **Fixed** | One error model and per-status states, restart-safe sessions, one idempotency key per submission (`c0297b0`, `5d4ff14`); concurrency guard, timeouts, Caddy error handling, `Retry-After` on every 503; `test_overload.py`; CI stops the API and checks the typed 503 |

## Blockers: a business cannot run on it yet

| # | Gap | Evidence | What "fixed" means |
|---|---|---|---|
| P1 | **A fresh production install can't make a sale.** `seed --policies-only` loads no products, customers or orders. No API route or screen creates a product or imports existing customers. Quotes need catalog prices, so no quote can be made. Without quotes there are no orders, invoices, payments or refunds. Only leads and tickets work. | `Product(` is constructed only in `app/seed/`; the API routes (`app/api/routes/`) have no catalog or customer writes | Product catalog management, plus customer/company/contact management with CSV import, plus opening balances (open invoices) |
| P2 | **Refund payouts go to a simulated gateway in production.** `main.py` and `worker.py` always build `SimulatedGateway`. In prod a "paid" refund is a row in `sim_gateway_payouts`; no money moves. | `app/main.py:60`, `app/worker.py:42`; RUNBOOK §10 | A `PayoutGateway` interface; prod refuses the simulator. Either a **manual payout mode** (finance pays from the bank and records the UTR, which FlowOps verifies and audits) or a real provider adapter (e.g. RazorpayX) with webhooks and reconciliation |
| P3 | **The UI does not look like a professional product.** System font, no icons, no design tokens. The run timeline dumps raw `null`/`[]` key-value pairs. Stat cards are bare numbers. The sign-in page is unbranded. Tables have no search, filters or detail pages. **0 `@media` queries**: unusable on a phone, where approvers often act. **0 focus styles**: weak keyboard accessibility. Dates use US format (`11/22/2026, 1:44:03 AM`) in an INR business. Screenshots were taken on an empty database. | `frontend/src/styles.css` (74 lines), `docs/screenshots/*.png`, `states.tsx:42` | A design system (tokens, Inter self-hosted, which CSP `font-src 'self'` allows; lucide icons), a rebuilt layout and every view, readable run timeline, detail drawers, search, en-IN formatting, responsive down to 375 px, visible focus, an axe check in Playwright, screenshots on a realistic demo seed |

## Important

| # | Gap | Evidence | What "fixed" means |
|---|---|---|---|
| P4 | **Invoices are not GST tax invoices.** A flat "simulated GST rate"; no GSTIN, HSN/SAC, place of supply or CGST/SGST/IGST split, and no invoice PDF. | `policies/catalog.py:69`; no such fields in `models/` | Either FlowOps stays the operations tracker and invoices come from the accounting system (Tally/Zoho Books) through an import/sync, **or** FlowOps gets GST fields, the tax split and a PDF |
| P5 | **No notifications.** An approver doesn't learn that a refund is waiting; escalations are silent; password resets need an admin. | no SMTP/notification code in `app/` | Email (SMTP) for approval requests, decisions, escalations and password-reset links; optional Slack/webhook |
| P6 | **Free text without a model fails on simple requests.** The owner's choice is no LLM at first. The rule parser answered "barcode scanner keeps jamming; please open a ticket" with "not understood". | `docs/screenshots/06-run-timeline.png` | Make the structured action forms the main path (guided, validated, pre-filled), with free text secondary. Or turn on a hosted model for the understanding step only (RUNBOOK §9) |
| P7 | **No monitoring or alerting.** Logs are JSON (good), but nothing alerts when the nightly backup fails, the worker stalls, the outbox has dead events, the disk fills or the API returns 5xx. | `deploy/backup.sh` has no failure signal; no metrics or error tracker | A health/heartbeat endpoint for the worker, a backup success ping (healthchecks-style), error tracking (Sentry or self-hosted GlitchTip), a disk check, and an alert channel |
| P8 | **No release management.** There are **0 git tags**, yet RUNBOOK §7's rollback says `git checkout <previous tag>`. Images are built on the server from `git pull`; no version is shown in the app; no staging step. | `git tag` is empty; RUNBOOK §7 | Tagged releases (`v1.0.0`), a CHANGELOG, the version in `/healthz` and the UI footer, a tested rollback |
| P9 | **No automated dependency or security scanning.** Today both scans are clean: `npm audit` 0, `pip-audit` 0 known vulnerabilities (run 2026-11-22 ~09:52). Nothing keeps them clean. CI runs `npm ci --no-audit`. | `.github/` has no dependabot; `ci.yml` | Dependabot (pip, npm, actions, docker), `pip-audit` + `npm audit` in CI, an image scan (Trivy) |

## Moderate

| # | Gap | What "fixed" means |
|---|---|---|
| P10 | Customer personal data (contacts' names, emails, phones) has no retention or erasure path. The hash-chained audit log makes naive deletion break the chain. India's DPDP Act 2023 applies. | Retention policy; erasure that redacts personal data without breaking the chain (keep PII out of hashed payloads, or hash a reference) |
| P11 | No MFA, although approvers authorize money movement. No SSO (documented). | TOTP for admin and finance approver roles at least |
| P12 | No load test; no DB `statement_timeout`; workflow runs execute inside the HTTP request (Caddy allows 120 s). | A k6/locust profile for the expected users, a statement timeout, numbers in the runbook |
| P13 | Single server, no HA (documented, acceptable for v1). Off-server backup copies are not set up yet. | Owner sets the off-site target; restore drill on the real server |

| P14 | **Error experience and overload behaviour** (owner, 2026-11-22 10:06:54). The dashboard shows raw codes (`ErrorBox` prints `code: detail`). Unknown routes show "Not found." as bare text. There's no error boundary, no offline or maintenance state, and no `Retry-After` handling. The client makes a new `Idempotency-Key` per request, so a user's retry isn't protected. On the server: no concurrency cap, no `statement_timeout`, and no friendly Caddy page when the API is down. | Phase 11 step 5b: friendly states per status, retries with backoff, one idempotency key per submission, concurrency cap, timeouts, Caddy error handling, load test |

## Checked and fine

HTTPS with HSTS and a strict CSP; only Caddy publishes ports (80/443), so the API's
`--forwarded-allow-ips=*` is safe; scrypt passwords, lockout, token revocation; rate limits in
PostgreSQL; bearer token in `sessionStorage` (no cookies, so no CSRF); `/auth/dev-token` returns 404
in prod (tested); prod refuses placeholder secrets and a frozen clock; bounded container logs;
read-only API/worker containers; nightly backups with a restore drill in CI; dependency scans clean
today.

## Owner decisions

Owner decisions 2026-11-22 09:55:59: P2 = **manual payout mode** (finance pays from the bank, enters the UTR; FlowOps verifies and audits; prod refuses the simulator); P4 = **accounting software issues tax invoices** (Tally/Zoho; FlowOps tracks and imports/syncs, no GST fields); P6 = **guided forms first** (structured actions are the main path; free text secondary; no LLM); scope = **Phase 11: P1 + P3 + P8/P9 quick fixes (+ P6 forms as part of the UI); Phase 12: P2, P5, P7; then the rest.**
