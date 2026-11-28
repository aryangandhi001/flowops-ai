# Phase 13: MFA for approvers, off-site backups, data retention and erasure, opening balances

## Context

v1.1.0 (Phase 12) was merged and tagged on 2026-11-28 at 12:35, and CI was green on `main`. The owner said "resume". These gaps remain from the audit (`docs/reports/production-gaps-2026-11-22.md`):

- **P11:** no MFA, although approvers authorise money movement (refunds, credit notes, discounts).
- **P13:** backups stay on the server unless an operator copies them by hand. Losing the disk loses the backups.
- **P10:** customer personal data (contact names, emails and phones, and what customers write) has no retention or erasure path. India's DPDP Act 2023 applies.
- **P1 remainder:** no opening balances. A business that starts using FlowOps cannot bring the invoices that are already unpaid in its accounting software.

P12's remainder (workflow runs execute inside the HTTP request) stays deferred. Production runs without a language model by decision, so runs are short.

**Owner decisions** (2026-11-28, asked in this session):
- **MFA is required for approvers and admins** (admin, finance manager, sales manager) and optional for everyone else. It uses an authenticator app (TOTP).
- **Off-site backups go to any S3-compatible storage** (AWS S3 Mumbai, Backblaze B2, Cloudflare R2, Wasabi, …), chosen at install. Copies are encrypted before upload.
- **Retention:**
  - typed requests, tool results and AI outputs are cleared after **1 year**;
  - email bodies are cleared after **90 days**;
  - business records (orders, invoices, payments, refunds, credit notes) and the audit trail are kept **8 years**;
  - admins can **erase one contact's personal data on request**.
  - All numbers can be changed in `deploy/.env`.
- **Opening balances: CSV import** of invoices already open in Tally or Zoho. Payments can be recorded against them; refunds cannot.

**Done means:**
- An approver or admin cannot sign in without a code from their authenticator app. They set it up at their first sign-in after the upgrade, and an admin (or the server CLI) can reset it.
- Every new backup is encrypted and copied off the server. If a copy is late or fails, admins are alerted. A restore from the off-site copy is tested in CI.
- Old free text is cleared on schedule. One contact's personal data can be erased on request. The audit chain still verifies after both.
- A business can import its open invoices and record payments against them.
- All of it is verified in CI on the production stack, and the benchmark is unchanged.

## Design principles

- **Benchmark protection, as in Phase 12.**
  - The benchmark uses the executor, not HTTP sign-in, so MFA does not touch it.
  - Opening balances change the `invoices` table. That change is declared in `benchmark/reports/heldout_declarations.md` **before coding**.
  - After each step, `make bench-validate` must still give 179/180 (SAL-040 as disclosed) and Config A on dev 59/59.
- **No new Python dependency.** TOTP uses `hmac`, `hashlib` and `struct` (RFC 6238 is short), and encryption for off-site copies is done by rclone. The dashboard gets one small, pinned QR-code library with no dependencies of its own.
- **The audit chain is never edited.** Erasure and retention change only mutable tables. The audit rows already mask emails and phones; from this phase they mask contact names too. Older audit rows keep contact names, which is documented as the audit trail's lawful retention.
- **Privileged clean-up runs as the owner role**, which already does housekeeping in `backup.sh`. The app role keeps "no DELETE anywhere". On-request erasure goes through one `SECURITY DEFINER` function that the app role may call and that is audited.
- **Shared host:** all heavy commands use `taskset -c 0-3,8-11 nice -n 19` while ORION's clean room holds CPUs 4-7. Nothing is written to `/mnt/d` while it is full.

## Step 1: MFA backend (P11)

**Secrets without storing secrets.** Each user's TOTP secret is `HMAC-SHA256(FLOWOPS_MFA_KEY, "totp:<user id>:<enrolment nonce>")`, truncated to 20 bytes and shown once as base32. The database stores only the random nonce, so a database leak alone yields no codes.
- `FLOWOPS_MFA_KEY` is a new secret. The installer generates it, and on re-run it **adds secrets that are missing** without changing existing ones, so upgraded servers get one.
- Production refuses to start without it.
- Rotating the key invalidates every enrolment (RUNBOOK).

**Migration 0008:**
- `users` gains `mfa_nonce`, `mfa_enabled_at`, `mfa_last_step` (replay guard) and `mfa_failed`.
- New table `mfa_recovery_codes`: user, SHA-256 of the code, `used_at`. Ten codes of 80 random bits each; a fast hash is enough at that entropy.

**`app/services/identity/mfa.py`:**
- `totp(secret, step)` checked against the RFC 6238 test vectors. A window of ±1 step (30 s) allows for clock drift.
- A code is refused if its step is not later than `mfa_last_step`, so it cannot be replayed.
- Wrong codes count towards the existing lockout (5 → 15 min) and are audited.
- Enrolment: `begin` (new nonce, returns the `otpauth://` URI and the secret text), then `confirm` (needs a valid code; returns ten recovery codes, shown once).
- `disable` (users who are not required to have MFA); `admin_reset` (audited; the user enrols again at next sign-in).
- CLI: `python -m app.admin reset-mfa EMAIL` for a locked-out owner.

**Sign-in:**
- When MFA is enabled, a correct password returns `{mfa_required: true, ticket}`. The ticket is a signed token valid 5 minutes and bound to `token_version`.
- `POST /auth/mfa {ticket, code | recovery_code}` returns the session token, with `amr: ["pwd","otp"]`.
- Both endpoints use the sign-in rate-limit bucket.

**Enforcement:**
- `MFA_REQUIRED_ROLES = {admin, finance_manager, sales_manager}`.
- An account in those roles without MFA gets `403 MFA_SETUP_REQUIRED` on every route except `/me`, the enrolment routes and sign-out, the same gate as `must_change_password`.
- Approval decisions additionally require `otp` in the token's `amr`, so a token issued before enrolment cannot approve.

**Tests: `test_mfa.py`:**
- RFC vectors; drift window; replay; lockout; recovery codes are single use; the ticket expires and is bound to `token_version`;
- the gate per role; approvals refused without `otp`; admin reset and the CLI;
- the installer adds a missing key without touching existing values;
- the audit chain verifies.

## Step 2: MFA in the dashboard, smoke and browser tests (P11)

- **Sign-in:** a second step, "Enter the 6-digit code from your authenticator app", with "Use a recovery code" as the alternative.
- **Set-up page:** shown at first sign-in for required roles, and under Account for others.
  - It shows a QR code and the secret as text, then asks for one code to confirm.
  - Then it shows the ten recovery codes, with Copy and Download buttons and an "I have saved them" check.
- **Account:** MFA status, new recovery codes, turn MFA off (only when the role allows it).
- **Users (admins):** an MFA column (on / required / off) and **Reset MFA** with a confirmation.
- **`scripts/prod_smoke.py` and Playwright:** the admin enrols on the fresh install. The tests compute TOTP codes themselves (Python `hmac`; Node `crypto`). A finance manager is added to the fresh-install test and enrols too. Using a recovery code and an admin reset are both exercised.
- **Vitest** for the code step and the set-up page.

## Step 3: Off-site backups (P13)

**A new `offsite` service** (optional; on when `FLOWOPS_OFFSITE_REMOTE` is set). It is built from a pinned rclone image plus the PostgreSQL client.
- It joins the outbound network (to reach S3) and the internal one (to record its result).
- It mounts `./backups` **read-only**.

**`deploy/offsite.sh`:**
- In a loop, it watches for new finished dumps (`flowops-*.dump`, never `.partial`).
- It uploads each one through an rclone **crypt** remote layered on the S3 remote. The passphrase is `FLOWOPS_OFFSITE_PASSPHRASE`, generated by the installer.
- It checks the upload (`rclone check` on size and hash) and removes remote copies older than `FLOWOPS_OFFSITE_KEEP_DAYS` (default 30).
- It writes heartbeat `offsite` (ok/error, file, bytes) through `psql` as the owner.
- Settings: `FLOWOPS_OFFSITE_REMOTE` (bucket and path), `FLOWOPS_OFFSITE_S3_PROVIDER`, `_ENDPOINT`, `_REGION`, `_ACCESS_KEY_ID`, `_SECRET_ACCESS_KEY`.

**Health check "Off-site copy":** it fails when the latest good backup has not been copied within 3 hours of being written, or when the last upload failed. That check feeds the same alerts and System health row as every other check. The backup ping to healthchecks.io now waits for the off-site copy when off-site is configured.

**`deploy/restore.sh --from-offsite [FILE|latest]`:** downloads and decrypts, then runs the existing verify, restore and migrate.

**CI production job:**
- A pinned MinIO container stands in for S3.
- After `backup-now`, the encrypted object must appear, and its bytes must not contain the dump's plain header.
- The off-site heartbeat must be ok.
- The restore drill then runs from the off-site copy instead of the local file.

**RUNBOOK:**
- setting up B2, R2 or S3 Mumbai, with least-privilege keys (write to one bucket);
- **storing the passphrase off the server**: without it the copies cannot be read;
- a quarterly restore drill.

## Step 4: Retention and erasure (P10)

**Settings:** `FLOWOPS_RETENTION_TEXT_DAYS=365`, `FLOWOPS_RETENTION_EMAIL_DAYS=90`.

**Migration 0009** adds owner-only SQL function `flowops_apply_retention(text_days, email_days)`. It runs nightly from `backup.sh`, after the dump, as the owner. The function:
- clears `workflow_runs.request_text`/`request_payload`, `tool_executions.args_redacted`/`result` and `llm_calls.output_json`/`error_detail` for finished runs older than `text_days`. Ids, statuses, hashes and timings stay, so metrics and the audit links still work;
- deletes LangGraph checkpoints of finished runs older than `text_days`;
- blanks sent or dead email bodies older than `email_days`;
- deletes password-reset tokens older than 30 days;
- returns counts, which are recorded in heartbeat `retention` and shown on System health.

**Erasure on request** (admins): Customers › contact › **Erase personal data**. It requires a reason and typing the contact's name to confirm. The `SECURITY DEFINER` function `flowops_erase_contact(contact_id)`:
- replaces the contact's name, email, phone and title with a tombstone ("Erased contact #12", `erased-12@erased.invalid`) and sets `erased_at`;
- replaces every occurrence of that name, email or phone with "[erased]" in tickets, run requests, tool executions, emails and AI outputs.
- **Not erased:** company names and business records (orders, invoices, payments), which are kept 8 years by law. The audit trail is not edited either; its emails and phones are already masked.
- A `contact.erased` audit row records who erased it and why, without the data.

**Going forward:** `full_name` and `contact_name` join the redacted keys, so new audit rows and logs carry contact ids, not names.

**Tests: `test_retention.py`:**
- each table is cleared at the right age and not before;
- the business tables are untouched;
- erasure finds the contact in every place, and a second contact with a similar name is untouched;
- the audit chain verifies after both;
- the app role can call the erase function, but not the retention function or any DELETE.

**CI:** after `backup-now`, the retention heartbeat is recorded.

## Step 5: Opening balances (P1 remainder)

**Benchmark declaration first** (`heldout_declarations.md`): the new invoice kind and nullable `order_id`. Every existing invoice is kind `order`, and the scenarios never create the new kind.

**Migration 0010:**
- `invoices.kind` (`order` | `opening_balance`, default `order`); `order_id` becomes nullable, with a CHECK that `kind = 'order'` exactly when `order_id` is set;
- `external_number` (the Tally or Zoho number; unique when present);
- `amount_paid` may start above zero for an opening balance, so it is recorded as one opening allocation (`payment.method = opening_balance`). The existing rule that invoice amounts derive from allocations still holds.

**Human-only tool `import_opening_invoices`** (finance managers and admins; all or nothing, like the other imports):
- CSV columns: external number, customer (company name or domain; must exist), issue date, due date, total, amount already paid, note.
- Status is derived (issued, partially paid, overdue). The tool refuses duplicates, a paid amount above the total, and unknown customers.

**Payments:**
- Matching works unchanged (amount, and invoice number in the memo); the memo matcher also recognises the external number.
- Refunds and credit notes on an opening-balance invoice are refused with "handled in your accounting software".

**Dashboard:** Finance › Invoices › **Import open invoices**, with the same dialog as the other imports, a preview and errors per row. Opening-balance invoices are marked with an "Opening balance" pill and show the external number.

**Tests:**
- `test_opening_balances.py`: import, duplicates, derived status, a payment settles one, refund refused, the matcher finds the external number;
- the fresh-install browser test imports one open invoice and records its payment;
- afterwards, `bench-validate` 179/180 and Config A dev 59/59.

## Step 6: Docs, release 1.2.0, PR

- **RUNBOOK:** MFA (enrolment, lost phone, reset, the key), off-site set-up and restore, retention and erasure (with the DPDP notes), and the opening-balance import.
- **Handbook** (rebuilt, QA 0, copied to `~/Downloads/FlowOps-Handbook`):
  - Ch. 14: MFA, TOTP internals, why the secret is derived rather than stored;
  - Ch. 4/14: retention, erasure and the hash chain;
  - Ch. 13/17: off-site copies and the restore drill;
  - Ch. 11: opening balances;
  - Ch. 15: the new screens;
  - Ch. 18 and Start-here.
- **README, CHANGELOG 1.2.0, gap report** (P10, P11, P13 and the P1 remainder fixed).
- **Version 1.2.0.** Then a PR; the owner merges, and `v1.2.0` is tagged after the owner's OK.

## Verification

- After each step: ruff, mypy --strict, import contracts, pytest on real PostgreSQL, tsc, Vitest and the build, pinned to cores 0-3 and 8-11 at nice 19.
- After steps 1 and 5 (and before the PR): `make bench-validate` 179/180 and Config A dev 59/59, both on the committed tree.
- CI's production job covers MFA enrolment and sign-in, the off-site upload and restore through MinIO, the retention heartbeat, and the opening-balance import with its payment.
- Screenshots of every new screen from the CI artifact are reviewed before the PR.
- One commit per step; PROGRESS and DEVLOG after each step; times from `date`.

## Risks and how they are handled

- **Locking out the owner.** Recovery codes, an admin reset, and the server CLI `reset-mfa` are all tested.
- **A lost off-site passphrase makes the copies useless.** The installer prints it once with a warning, the RUNBOOK says where to keep it, and System health shows whether off-site is configured.
- **Erasure misses a place where data lives.** The test seeds the contact's details into every text column that can hold them and asserts that none remain. A meta-test fails if a new text or JSON column appears without being classified as either erased or business record.
- **Opening balances leak into benchmark invariants.** The declaration comes first, existing rows default to `order`, and validate plus A dev are re-run after the step.
