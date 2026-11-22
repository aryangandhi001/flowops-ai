# Phase 12: real refunds (manual payouts), email notifications, alerting

## Context

v1.0.0 (Phase 11) was merged and tagged on 2026-11-22 at 19:17. The owner asked whether FlowOps is production-ready and could be sold. The honest answer was: not fully. Three gaps remain from the audit (`docs/reports/production-gaps-2026-11-22.md`):

- **P2:** in production, refunds "pay" into `SimulatedGateway`; no money moves. `main.py:68` and `worker.py:42` always build it.
- **P5:** there are no notifications. Approvers, escalation queues and finance learn nothing unless they open the dashboard.
- **P7:** there is no alerting. A failed nightly backup, a stopped worker or a server outage go unnoticed.

The owner said "yess start".

**Owner decisions** (2026-11-22, asked in this session):
- Payout mode: **manual**. Finance pays from the bank, then enters the UTR. FlowOps verifies and audits it, and **prod refuses the simulator** (decision of 09:55:59).
- **Recording a payout:** anyone who may process refunds (finance analysts, finance managers, support agents). No new permission; the existing `refund.process` is reused.
- **The customer's ticket resolves when the UTR is recorded**, not at approval.
- **Alerts:** email to admins, plus a free healthchecks.io check pinged every minute (it alerts when the whole server goes silent). An optional Slack-style webhook.
- **Self-service "Forgot password?" by email link:** included.

**Done means:**
- On a production install, an approved refund waits in a "Payouts to make" queue until someone records the bank reference. Recording it marks the refund paid, issues the credit note, updates the invoice, resolves the ticket and is audited.
- Approvers, queues and finance get emails.
- Users can reset their own password by email link.
- Admins are emailed when a backup fails, the worker stalls, events die or the disk fills. healthchecks.io alerts if the server goes silent.
- All of it is verified in CI on the production stack, and the benchmark is unchanged.

## Design principles

- **Benchmark protection.** The harness keeps `SimulatedGateway` explicitly (`evaluation/runner.py:138`). New behaviour sits only in branches that manual mode triggers: `settle_refund` handler, Config A/C playbook, run verifier.
  - Declare it in `benchmark/reports/heldout_declarations.md` **before coding**.
  - Afterwards, `make bench-validate` must still give 179/180 and Config A on dev 59/59.
  - New human-only tools go into `HUMAN_ONLY_TOOLS` (`tools/catalog.py`), so `default_registry` and Config B's prompt are unchanged.
- **Notifications read the database; they do not touch the executor.** Approvals and escalations are created inside the benchmarked executor. Instead of adding domain events there, a worker step scans new rows (pending approvals, decided approvals, open escalations, payouts due) and enqueues emails with a unique dedupe key, so each email is created exactly once.
- **The backup container has no internet** (`internal: true`). It records its result in the database; the worker (which has outbound access) reports and pings on its behalf.

## Step 1: Manual payout mode (backend, P2)

**Gateway abstraction**
- `app/gateway/base.py`: a `PayoutGateway` Protocol, `PayoutResult`, `GatewayTimeoutError`, `GatewayRejectedError` (moved from `simulated.py`, which re-exports them so nothing breaks), and a new `PayoutAwaitingManualError`.
- `app/gateway/manual.py`: `ManualPayoutGateway(engine)`.
  - If a `refund_payouts` row exists for the refund with the same amount, it returns `PayoutResult(reference=UTR)`.
  - If the amount differs, it raises `GatewayRejectedError`.
  - If there is no row, it raises `PayoutAwaitingManualError`.
  - FlowOps itself never moves money.
- `app/gateway/factory.py: build_gateway(settings, engine)`, used by `main.py` and `worker.py`.

**Settings** (`core/config.py`)
- `payout_mode: Literal["simulated","manual"] = "simulated"`.
- The prod validator refuses `simulated` ("refunds would be marked paid without moving money").
- `payout_overdue_hours = 48`.
- `deploy/compose.yaml` sets `FLOWOPS_PAYOUT_MODE=manual`. The dev compose and the benchmark stay simulated.

**Migration 0005**
- Table `refund_payouts`:
  - columns: `refund_request_id` (FK, unique), `reference` (the UTR; unique: one bank reference can't settle two refunds), `method` (neft, rtgs, imps, upi, cheque, other), `amount` (CHECK > 0), `paid_on`, `recorded_by` (FK users), `note`, `created_at`;
  - app role: SELECT and INSERT only, so a record is immutable once written.
- A `payout_overdue` value added to the escalation reason CHECK.

**`settle_refund`** (`tools/refund_tools.py:_settle_handler`)
- It catches `PayoutAwaitingManualError`: the refund stays `processing`, and the result says `{"awaiting_payout": true, ...}`.
- Its postcondition accepts that state, checking it against `refund_payouts` instead of `sim_gateway_payouts`.
- The simulated path is untouched.

**New human-only tool `record_refund_payout`** (permission `refund.process`, critical). It reuses `refunds.settle` (`services/finance/refunds.py:127`) and `tickets.resolve` (`services/support/tickets.py:132`).
- Args: `refund_number`, `reference` (normalised upper case, `^[A-Z0-9]{6,22}$`), `method`, `amount` (must equal the refund amount), `paid_on` (not in the future on the business clock), `note`.
- Steps:
  1. lock the refund and require `processing`;
  2. insert the payout row (a duplicate UTR is refused with the refund it already settled);
  3. `refunds.settle(gateway_reference=reference)`: processed, paired credit note, invoice amounts;
  4. resolve the linked ticket (ResolutionType.REFUND) if it is open.
- Postconditions verify all four.

**`correct_refund_payout_reference`** (finance manager, reason required, audited, old value kept in the audit row): a mistyped UTR is a real-world certainty.

**Workflows**
- `workflows/config_a/playbooks.py:_process_refund` (Config C reuses it): when `awaiting_payout` comes back, complete the run with "Refund RF-… of ₹… approved; finance pays it from the bank and records the bank reference; the ticket closes then", and **do not resolve the ticket**.
- `workflows/verify.py:_refund`: in that case expect `processing`, no payout yet, and the ticket not resolved. Otherwise the current check is unchanged.

**Reconciler** (`outbox/reconciler.py`)
- Manual mode: refunds in `processing` with no payout row and older than `payout_overdue_hours` get **one** `payout_overdue` escalation to finance managers.
- Simulated mode: unchanged.

**API**
- `POST /finance/refunds/{n}/payout` and `POST /finance/refunds/{n}/payout/correction`, both direct actions.
- `RefundRow` gains `awaiting_payout` and `payout` (reference, method, paid_on, recorded_by_name).
- A `?due=true` filter on the refunds list.
- `/auth/config` gains `payout_mode`.
- Direct-action area: finance.

**Tests: `test_manual_payouts.py`**
- prod refuses simulated;
- a Config A refund ends `awaiting_payout`, with the run verified and the ticket still open;
- recording the payout settles everything, and the audit chain verifies;
- refused: a duplicate UTR, an amount mismatch, a future date, the wrong state, a sales rep;
- allowed: a support agent;
- idempotent replay;
- the correction;
- the reconciler escalates an overdue payout exactly once;
- simulated mode is unchanged (the existing suite).

## Step 2: Payout UI and the refund in the fresh-install test (P2)

- **Finance → Refunds:**
  - a "Payout due" pill and filter, and a count in the sidebar;
  - the refund drawer shows: the amount to pay, the customer, the invoice, and *how the customer paid* (allocated payments' method and reference, so finance can find the account);
  - a "Record payout" form (UTR, method, paid on, amount locked), with a confirmation dialog repeating the UTR and amount ("this marks the refund paid, issues the credit note, closes the ticket");
  - a "Correct reference" action for finance managers.
- **Overview:** finance and support roles get "Payouts to make" in "Waiting for you".
- **Run detail:** shows the "awaiting payout" state readably.
- **`e2e/first-sale.spec.ts`** is extended into "first sale and first refund" on the CI production stack, in manual mode. After the invoice is paid:
  1. the support agent requests a refund;
  2. finance processes it (with approval when it is above the limit);
  3. it appears under Payouts due;
  4. finance records the UTR;
  5. the refund shows processed, the credit note appears, the invoice shows the refunded amount and the ticket is resolved.

## Step 3: Email notifications (P5)

**Settings**
- `smtp_host`, `smtp_port` (587), `smtp_username`, `smtp_password` (secret), `smtp_from`, `smtp_security` (starttls|ssl|none), `public_url` (for links).
- Email is on when `smtp_host` is set. If SMTP is unset in prod, the server still starts; it logs a warning and shows it on the System page (step 5).

**Migration 0006**
- Table `notifications`: kind, unique `dedupe_key`, recipient user and email, subject, text and HTML body, status (pending, sent, failed, dead), attempts, next attempt, last error, timestamps.

**`app/notifications/planner.py`** (a worker step, every 15 s). It scans and enqueues:
- **approval requested:** active users whose role may decide it, excluding the requester;
- **approval decided:** the requester, with the note;
- **new escalation:** users of the assigned role;
- **payout due:** finance analysts and managers;
- **payout overdue:** finance managers;
- **alerts** (step 5): admins;
- **reset links** (step 4).

On first start it only picks up items from the last 24 h that are still actionable, so nobody gets a flood of old mail.

**`sender.py`**
- stdlib `smtplib` and `EmailMessage`; one connection per batch; a 10 s timeout;
- retries at 1 m, 5 m, 30 m and 2 h, then dead (dead ones show on the System page);
- plain text plus escaped minimal HTML, rupee formatting, a link to the exact record (`/approvals`, `/finance?tab=refunds&open=RF-…`). No secrets, and no customer contact details in emails.

**Dev and tests**
- Dev without SMTP: a console sink logs each email.
- Unit tests use a fake transport.

**CI production job**
- A Mailpit container through `deploy/compose.ci.yaml`. After the browser flows, the Mailpit API must show the approval-request email to the finance manager and the payout-due email.

## Step 4: Forgot password by email (P5)

- **Table** `password_reset_tokens` (in migration 0006): user, sha256 of the token (unique), expires after 30 min, `used_at`, requesting IP. Only the hash is stored.
- **`POST /auth/password-reset/request {email}`:**
  - always 202 with the same message, so it never reveals whether an account exists;
  - rate-limited per IP (login bucket) and per email (3 an hour);
  - active users with a password get a link by email.
- **`POST /auth/password-reset/confirm {token, new_password}`:**
  - the token must be unexpired and unused;
  - it applies the existing password rules, bumps `token_version` (every session signed out), clears the lockout, and writes an audit row.
- **Dashboard:**
  - "Forgot your password?" on the sign-in page (shown only when `/auth/config` says email is configured);
  - a `/reset-password?token=…` page.
- **Tests:**
  - backend: enumeration-safe response, expiry, single use, rate limit, sessions revoked, audit;
  - Vitest: both pages;
  - CI: read the link from Mailpit, reset, sign in.

## Step 5: Health and alerting (P7)

- **Migration 0007:**
  - `system_heartbeats` (component, `last_ok_at`, `last_error_at`, detail);
  - `system_alerts` (condition, firing or ok, since, `last_notified_at`).
- **Heartbeats:**
  - The worker upserts its heartbeat every 30 s.
  - `deploy/backup.sh` records success or failure (with the free space of `/backups`) through `psql` as the owner, which it already uses.
- **`app/health/checks.py`** checks:
  - worker heartbeat older than 2 min;
  - last good backup older than 26 h, or a failure since;
  - dead outbox events;
  - outbox events pending for more than 10 min;
  - dead notifications;
  - overdue payouts;
  - free disk under 10 % (API container root and backups volume);
  - SMTP not configured.
- **Alerting:** the worker evaluates the checks every minute.
  - A new failing condition emails the admins and posts to `FLOWOPS_ALERT_WEBHOOK_URL` (a Slack-compatible `{"text"}`) once.
  - Recovery sends one "resolved".
  - Repeats wait at least 6 h.
- **External monitors:** the worker pings `FLOWOPS_HEALTHCHECK_PING_URL` every minute while it can reach the database, with a 5 s timeout. A failed ping is logged and never crashes the worker.
  - healthchecks.io alerts the owner when pings stop: server down, worker dead or database dead.
  - The worker pings `FLOWOPS_BACKUP_PING_URL` when it sees a new successful backup.
- **API and dashboard:** `GET /api/v1/admin/system` (admins), and an Admin → **System health** page with status rows: worker, last backup, outbox, email delivery, disk, payout mode, version.
- **Tests:**
  - each check, using injected time and statvfs;
  - an alert fires once, then recovers;
  - the webhook payload;
  - the ping timeout is survived;
  - in CI, `backup-now` then the System page shows the backup as OK.

## Step 6: Docs, release 1.1.0, PR

- **RUNBOOK:**
  - working the payout queue, and correcting a UTR;
  - SMTP setup (Zoho Mail, Google Workspace, Amazon SES, Brevo);
  - healthchecks.io setup (two checks: server, backup);
  - what each alert means and what to do;
  - forgot-password.
- **Handbook** (rebuilt, QA 0, copied to `~/Downloads/FlowOps-Handbook`):
  - Ch. 11: refunds in manual mode;
  - Ch. 13: heartbeats and alerting;
  - Ch. 14: reset-token security and email content rules;
  - Ch. 15: payout and reset screens;
  - Ch. 17: compose, Mailpit in CI;
  - Ch. 18 and Start-here.
- **README, CHANGELOG 1.1.0, gap report** (P2, P5 and P7 fixed).
- **Version 1.1.0** (`test_version.py` keeps the files in step).
- **PR #4**; tag `v1.1.0` after the owner merges and says OK.

## Verification

- After each step: `make check` (ruff, mypy --strict, pytest on real PostgreSQL, import contracts, `tsc`, Vitest, build).
- After step 1: `make bench-validate` must give 179/180 (SAL-040 as disclosed), and Config A on dev 59/59, both on the committed tree.
- CI: all 6 jobs. The production job gains:
  - manual payout mode;
  - the refund in the fresh-install test;
  - Mailpit emails;
  - the reset-link flow;
  - the backup heartbeat on the System page.
- Real-browser review of the new screens (payouts queue, record payout, System health, reset pages) with realistic data (`demo_activity.py` extended with payouts due). Screenshots and axe.
- The host is shared: suites run at nice 19 on cores 0–3. Ask ORION before anything long.

## Working rules

- Branch `phase-12-payouts-notifications` from `main` (`f928ebb`), plus the notes commit.
- One commit per step; PROGRESS/DEVLOG after each step; times from `date`.
- The owner merges. Pushing a tag needs the owner's OK.

## Out of scope (later)

- Real payment-provider APIs (RazorpayX and similar; manual mode was chosen).
- Per-user notification preferences and digests.
- SMS and WhatsApp.
- Error tracking (Sentry/GlitchTip).
- MFA (P11), data retention and erasure (P10), HA and off-site backup automation (P13), opening balances, accounting sync (P4).
