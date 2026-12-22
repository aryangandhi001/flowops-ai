# FlowOps production runbook

One Linux server with Docker, everything in `deploy/compose.yaml`. This page is for the person who
installs and runs it. Every command runs from the repository root on the server.

```text
internet ──80/443──> caddy (HTTPS, headers, dashboard files) ──> api (2 workers) ──> db (PostgreSQL 16)
                                                                worker (outbox, reconciler) ──┘
                                                                backup (nightly pg_dump) ──────┘
```

Only Caddy publishes ports. The database and the backup job are on an internal-only network.

## 1. Requirements

* A Linux server (Ubuntu 24.04 LTS tested in CI), 2 vCPU, 4 GB RAM, 20 GB disk is enough to start.
* Docker Engine with the compose plugin (`docker compose version`), `git`, `openssl`.
* A DNS name (`A`/`AAAA` record) pointing at the server **before** the first start, so Caddy can get
  a certificate. Ports 80 and 443 open to the internet (both: 80 answers the certificate challenge
  and redirects to HTTPS).
* Firewall: allow only SSH, 80 and 443. With ufw:
  `ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw allow 443/udp && ufw enable`.
  Docker publishes ports through iptables directly; nothing else is published, so nothing else is
  reachable.

## 2. Install

```bash
git clone https://github.com/aryangandhi001/flowops-ai.git && cd flowops-ai
./deploy/install.sh
```

It asks for the hostname, a contact email for certificates, and the first administrator's email,
name and password (12+ characters; typed twice, never echoed). It generates every secret into
`deploy/.env` (mode 600), builds the images, starts the stack, waits until all services are
healthy and prints the URL. Re-running it is safe.

**Copy `deploy/.env` somewhere safe** (a password manager). The database passwords in it are needed
to use the backups on a new server.

The production database starts **empty** apart from the business policies (refund limits,
discount approvals...) and the internal `system` account. There are no demo users or records.

## 3. Users

* Sign in as the administrator, open **Users**, add people with a role and a temporary password.
  Give them the temporary password directly; they must choose their own at first sign-in.
* Roles: `sales_rep`, `sales_manager`, `support_agent`, `finance_analyst`, `finance_manager`,
  `admin` (permission matrix: `docs/architecture/05-security-approvals.md` §2). Admins manage
  users and policies but cannot approve money movements.
* Leaver: **Deactivate**. Their sessions end immediately.
* Forgotten password: **Reset password** (gives a new temporary one; also unlocks the account).
* Locked out after 5 wrong passwords: the lock lifts after 15 minutes, or **Unlock**.
* Without the dashboard (e.g. the only admin is locked out):

  ```bash
  DC="docker compose -f deploy/compose.yaml --env-file deploy/.env"
  $DC exec api python -m app.admin list-users
  $DC exec api python -m app.admin unlock --email you@company.com
  $DC exec api python -m app.admin reset-password --email you@company.com
  $DC exec api python -m app.admin create-admin --email second@company.com --name "Second Admin"
  ```

### First day: from an empty install to the first sale

Everything below is done in the dashboard; no command line. The same sequence runs in CI on every
change (`frontend/e2e/first-sale.spec.ts`).

1. **People.** As the administrator, open **Users** and add at least one sales rep and one finance
   analyst (and managers, who approve refunds and discounts above the limits).
2. **Products.** **Catalog → Import**: download the template, fill it from your price list
   (`sku`, `name`, `unit_price` before GST, `is_physical` yes/no), save as CSV (UTF-8), choose the
   file. Every row is checked first; nothing is imported until all rows are valid. A sales
   manager or admin can also add and edit products one by one. Changing a price never changes
   existing quotes or orders.
3. **Customers.** **Customers → Import**: one row per contact; repeat the company name for more
   contacts; `customer` = yes makes the company a customer (gets a customer number) with its
   `payment_terms_days` (other than 30 needs a finance manager or admin). A name that looks like
   an existing company is refused until you tick "these are different companies".
4. **First sale** (a sales rep): **Sales → New lead** (pick the company and product) → in the
   lead, **Score and qualify** → **Create opportunity** → build the quote from the catalog →
   **Issue to customer** → **Customer accepted** (this creates the order; the worker invoices it).
5. **Money** (finance): open the invoice (**Finance**) → **Record payment** (the customer and the
   outstanding amount are filled in; enter the bank reference / UTR). The worker matches an
   unambiguous payment to the invoice; anything ambiguous goes to the finance analysts'
   **Escalations** queue.

Tax invoices themselves come from your accounting software (Tally, Zoho): FlowOps tracks the
amounts, payments, refunds and credits against them.

## 4. Everyday operation

```bash
DC="docker compose -f deploy/compose.yaml --env-file deploy/.env"
$DC ps                       # every service "running" / "healthy"
$DC logs -f api              # JSON lines; each request has a request_id (also in X-Request-ID)
$DC logs --since 1h worker
$DC restart api worker
```

* Health: `https://<domain>/healthz` answers `{"status":"ok"}`; **Admin > System health**
  and the alerts in section 13 cover the rest.
* Logs are capped at 5 × 10 MB per service (Docker json-file rotation).
* Rate limits (per minute): 10 sign-in attempts per IP; per user 20 workflow runs, 60 other writes,
  600 reads. Over the limit: HTTP 429 with `Retry-After`. Tune in `deploy/.env`
  (`FLOWOPS_RATE_LIMIT_*`) and `$DC up -d`.
* Audit trail: the **Audit** page (or `GET /api/v1/audit-logs/verify`) re-checks the hash chain.
  Sign-ins (including failures and lockouts) and every user-management change are in it.

## 5. Backups

* The `backup` service writes `deploy/backups/flowops-YYYYMMDD-HHMMSS.dump` every day at
  `FLOWOPS_BACKUP_TIME` (default 02:30, `FLOWOPS_TIMEZONE`), checks each archive is readable, and
  deletes dumps older than `FLOWOPS_BACKUP_KEEP_DAYS` (default 14). Files are root-only: they hold
  business data and password hashes.
* **Copy them off the server.** A backup on the same disk does not survive losing the disk. For
  example, a nightly root cron job after the backup time:
  `rsync -a /path/to/flowops-ai/deploy/backups/ backup-host:/srv/flowops-backups/`
  (or `rclone copy` to object storage with server-side encryption).
* Backup now (before an upgrade): `./deploy/backup-now.sh`
* Check a backup without touching live data (restores it into a scratch database and checks it):
  `$DC exec backup /bin/sh /opt/flowops/backup.sh verify /backups/flowops-....dump`
* Failures are alerted (section 13); details in `$DC logs backup`.

## 6. Restore

```bash
./deploy/backup-now.sh                                   # keep the current state, just in case
./deploy/restore.sh deploy/backups/flowops-20261122-023000.dump
```

It asks for confirmation, stops the API and worker, replaces the database with the dump, re-runs
migrations and starts everything. Everything written after the dump was taken is gone. CI runs
this exact sequence on every change (backup, change data, restore, check the change is gone and the
audit chain still verifies).

**New server from scratch:** install Docker, clone the repository, put the saved `deploy/.env` in
place, copy the dump into `deploy/backups/`, run `./deploy/install.sh` (it keeps the `.env`; skip
the admin prompt with Ctrl-C if it appears, the restore brings the accounts back), then
`./deploy/restore.sh deploy/backups/<file>`.

## 7. Upgrades

Releases are tagged `vX.Y.Z`; `CHANGELOG.md` says what each one changes. Upgrade to a release,
never to an untagged commit:

```bash
./deploy/backup-now.sh                       # always first: the way back if a migration goes wrong
git fetch --tags && git checkout vX.Y.Z
docker compose -f deploy/compose.yaml --env-file deploy/.env up -d --build --wait
curl -s https://<domain>/healthz             # {"status":"ok","version":"X.Y.Z"}
```

The `migrate` job applies new database migrations before the API starts; if it fails, the API
does not start and the old containers are already stopped: read `$DC logs migrate`.

**New settings in a release.** Run `./deploy/install.sh` once after checking out the tag: it adds
secrets the new release needs to `deploy/.env` (it never changes values already set) and leaves
everything else alone. Version 1.2.0 adds `FLOWOPS_MFA_KEY` and `FLOWOPS_OFFSITE_PASSPHRASE`;
without the MFA key the API refuses to start. After upgrading to 1.2.0, admins, finance managers
and sales managers set up two-step sign-in at their next sign-in (section 15).

**Rollback.** Check out the previous tag (`git tag --sort=-v:refname | head` lists them) and run
the same `up -d --build --wait`. If the new release had already migrated the database, also
restore the backup taken before the upgrade (section 6): migrations are not reversed
automatically. The version the server runs is in `/healthz` and in the dashboard's user menu.

## 8. Secrets

* **JWT secret:** a new value in `deploy/.env` + `$DC up -d` signs everyone out (use after a
  suspected leak).
* **Database passwords** are fixed when the database is first created. To change one: set it in
  PostgreSQL first, then in `deploy/.env`, then `$DC up -d`:
  `$DC exec db psql -U flowops -c "ALTER ROLE flowops_app PASSWORD 'new-value'"`.
* Never put real secrets in the repository; `deploy/.env` and `deploy/backups/` are git-ignored
  and excluded from image builds.

## 9. Turning on a language model

The system runs without a model: deterministic rules (Config A) and Config C's rule fallbacks. To
use one, set in `deploy/.env`, then `$DC up -d`:

```text
FLOWOPS_LLM_PROVIDER=anthropic
FLOWOPS_LLM_MODEL=claude-sonnet-5-5
FLOWOPS_LLM_API_KEY=<key>
```

(or `openai_compatible` with `FLOWOPS_LLM_BASE_URL`). Model output never writes directly: every
change still goes through the same tools, permission checks, policies and approvals. The benchmark
figures in the README were measured with a local 3B model; a hosted model has not been benchmarked.

What leaves the server: the typed request and the facts needed to answer it. Email addresses, phone
numbers, UPI ids, Aadhaar, PAN, card and bank account numbers are replaced by placeholders first and
put back in the model's reply on the server (no setting turns this off for a hosted model). **People's
names, postal addresses and company names are still sent**, so check that your agreement with the
provider covers them. Any server that is not on `localhost` counts as hosted.

## 10. Capacity and overload

What people see when the server is busy, restarting or down, and the numbers measured on a test
machine. Every case answers fast with the same error shape (problem+json with `Retry-After`); the
dashboard says what is going on and retries reads by itself. Writes are never retried
automatically, and a refused request changed nothing.

| Situation | Answer | The dashboard shows |
|---|---|---|
| More requests than an API worker takes at once (`FLOWOPS_MAX_CONCURRENT_REQUESTS`, 32 per worker) | waits up to `FLOWOPS_OVERLOAD_QUEUE_SECONDS` (2 s) for a slot, then `503 OVERLOADED`, `Retry-After: 5` | "FlowOps is busy right now. Try again in 5 s." |
| Every database connection busy for 5 s (`FLOWOPS_DB_POOL_TIMEOUT_SECONDS`) | `503 DEPENDENCY_UNAVAILABLE`, `Retry-After: 5` | "Service temporarily unavailable … Your data is safe." |
| A query runs longer than 15 s (`FLOWOPS_DB_STATEMENT_TIMEOUT_MS`, application role only) | PostgreSQL cancels it; `503 DEPENDENCY_UNAVAILABLE` | same |
| Database down | `503 DEPENDENCY_UNAVAILABLE` | same |
| One user over a rate limit (section 4) | `429 RATE_LIMITED`, `Retry-After` = seconds left in the minute | "Too many requests. Please wait N s." |
| API restarting (upgrade, crash) | Caddy keeps trying for 5 s; most requests just wait | nothing, or a short delay |
| API down longer | Caddy: `503 SERVICE_UNAVAILABLE`, `Retry-After: 10`; pages still load | "FlowOps is restarting"; a signed-in user stays signed in and the page comes back by itself |
| Request body over 1 MB | Caddy: `413 PAYLOAD_TOO_LARGE` | "split a large import into smaller files" |
| More than 200 connections per worker (`FLOWOPS_API_CONNECTION_LIMIT`, uvicorn's backstop) | uvicorn refuses; Caddy turns it into `503 OVERLOADED` with `Retry-After` | "FlowOps is busy right now" |

**Measured** 2026-11-22 with `scripts/load_test.py` (signed-in users, the dashboard's read mix:
runs, approvals, escalations, tickets, invoices, catalog, companies, orders, quotes), through the
production Caddyfile, 2 API workers, PostgreSQL 16, everything plus the load generator sharing
4 CPU cores of a laptop (per-user read limit raised for the capacity rows, default for the last):

| Load | Requests/s answered | p50 | p95 | p99 | Errors |
|---|---|---|---|---|---|
| 10 at once | 145 | 66 ms | 87 ms | 126 ms | none |
| 20 at once | 171 | 113 ms | 172 ms | 222 ms | none |
| 40 at once | 183 | 198 ms | 376 ms | 479 ms | none |
| 300 at once, no back-off (direct to the API) | 157 | 1.7 s | 2.3 s | 2.5 s | none: requests queued under 2 s |
| 800 at once, no back-off (through Caddy) | 85 | (client-bound) | | | none; no 5xx, no hang |
| guard set to 4 slots / 0.1 s, 100 at once | 81 | | | | 161 × `503 OVERLOADED`, all with `Retry-After`; no 500 |
| default limits, 2 users, 20 at once | 79 | 155 ms | 217 ms | 397 ms | 20 × `429`, all with `Retry-After` |

Reading it: one small server answers roughly 150-180 dashboard reads a second, which is far more
than a team of tens of people generates (a person clicking around makes a few requests a second
at most). Past that, requests wait briefly instead of failing; far past it, they are refused fast
with a "busy" answer. The 800-at-once row was limited by the load generator itself (one Python
process on the same cores), not by the server, whose own timings stayed under 2 s.

Check your own server after installing (quiet hour; reads only; needs a user's password):

```bash
export FLOWOPS_LOAD_PASSWORD='...'
python3 scripts/load_test.py --base https://<domain> --emails you@company.com \
    --concurrency 20 --duration 30
```

It exits non-zero on any 500, a 429/503 without `Retry-After`, or a request with no answer
within 15 s. To give the API more room on a bigger server: raise `FLOWOPS_API_WORKERS` (one per
CPU core is a good start; each worker opens up to `FLOWOPS_DB_POOL_SIZE` +
`FLOWOPS_DB_MAX_OVERFLOW` = 10 database connections, and PostgreSQL allows 100).

## 11. Payouts to make (refunds)

FlowOps never moves money. Refunds are paid by finance from the company's bank account and the
bank reference (UTR) is recorded in FlowOps, which then completes the refund, issues the paired
credit note, updates the invoice and closes the customer's ticket. Production always runs this way
(`FLOWOPS_PAYOUT_MODE=manual`; the API refuses to start in the simulated mode).

1. A refund is requested (support, a form or a free-text request) and processed; above the
   auto-approval limit a finance manager approves it first.
2. It appears under **Finance > Refunds > Payout due** (count in the sidebar, "Payouts to make"
   on the Overview), and finance analysts and managers get an email.
3. Open it: the drawer shows the amount, the customer and **how the customer paid** (the payment
   references allocated to the invoice), so you can send the money back the same way.
4. Pay it from the bank (NEFT, RTGS, IMPS, UPI or cheque), then enter the **UTR**, the method and
   the date, and confirm. The amount is always the full refund; one UTR can settle one refund only.
5. A mistyped UTR is corrected by a finance manager (**Correct reference**, with a reason); the old
   value stays in the audit log. Amount and date cannot be changed.

An approved refund nobody has paid within `FLOWOPS_PAYOUT_OVERDUE_HOURS` (default 48) raises one
`payout_overdue` escalation for finance managers and shows on System health.

Orders must be marked **shipped** and **delivered** (Support > Orders, by sales managers, support
agents or admins) before they can be refunded or replaced: the return window counts from the
delivery date, which can be entered late with its real date.

## 12. Email

FlowOps emails approvers, escalation queues and finance (payouts due), sends password-reset links
and alerts admins. Set your provider's SMTP details in `deploy/.env` and apply with `$DC up -d`:

```bash
FLOWOPS_SMTP_HOST=smtp.zoho.in          # Google Workspace: smtp.gmail.com (an app password)
FLOWOPS_SMTP_PORT=587                   # Amazon SES: email-smtp.ap-south-1.amazonaws.com
FLOWOPS_SMTP_USERNAME=flowops@yourcompany.in   # Brevo: smtp-relay.brevo.com
FLOWOPS_SMTP_PASSWORD=...
FLOWOPS_SMTP_FROM=FlowOps <flowops@yourcompany.in>
FLOWOPS_SMTP_SECURITY=starttls          # ssl for port 465
```

* Use a sender address on your own domain with SPF and DKIM set up at your provider, or mail
  lands in spam.
* Without a host the server still runs, but nobody is emailed and "Forgot your password?" is
  hidden; System health shows this as a problem.
* Delivery is retried after 1, 5 and 30 minutes and 2 hours; then the email is listed on System
  health as undeliverable (check the SMTP settings and the recipient address).
* Emails carry business numbers, amounts and company names, never customer contact details or
  secrets. A password-reset email's stored copy is blanked once it is sent.

## 13. Alerts and monitoring

**Admin > System health** shows the checks below; the worker runs them every minute and emails
every active admin when one starts failing (again at most every 6 hours while it lasts) and when
it recovers. Optionally `FLOWOPS_ALERT_WEBHOOK_URL` (a Slack-compatible incoming webhook) gets the
same messages.

| Check | Fails when | What to do |
|---|---|---|
| Background worker | no heartbeat for 2 minutes | `$DC up -d worker`; read `$DC logs --since 1h worker` |
| Nightly backup | the last backup failed, or none succeeded for 26 h | `$DC logs backup`; run `./deploy/backup-now.sh` |
| Backup disk space | under 10 % free where backups are written | copy old dumps off the server, lower `FLOWOPS_BACKUP_KEEP_DAYS` |
| Undelivered events | an event failed 5 times (last 7 days) | each has an escalation for finance managers; fix the cause, then handle it there |
| Event delivery | events wait more than 10 minutes | the worker is down or stuck |
| Email | SMTP not configured (production) | section 12 |
| Email delivery | an email failed 5 times (last 7 days) | SMTP settings, recipient address |
| Refund payouts | an approved refund is unpaid past `FLOWOPS_PAYOUT_OVERDUE_HOURS` | section 11 |
| Server disk space | under 10 % free | Docker images (`docker image prune`), logs, backups |

An alarm from inside cannot report that the whole server is down, so also set up two free checks
at healthchecks.io (or any service that alerts when pings stop):

1. "FlowOps server", period 1 minute, grace 5 minutes: put its ping URL in
   `FLOWOPS_HEALTHCHECK_PING_URL`. The worker pings it every minute while it can reach the
   database; if the server, the worker or the database dies, healthchecks.io emails you.
2. "FlowOps backup", period 1 day, grace 2 hours: its URL in `FLOWOPS_BACKUP_PING_URL`. The worker
   pings it once after each good backup.

Apply with `$DC up -d`. Failed pings are only logged; they never stop the worker.

## 14. Forgot password

With email configured, the sign-in page offers **Forgot your password?**. The link in the email
works once, for 30 minutes; using it signs the person out everywhere and clears a lockout. The
page answers the same whether or not the email has an account, and requests are limited per IP
(like sign-in) and to three an hour per account. Admins can still reset a password from **Users**
or with `python -m app.admin reset-password` (section 3).

## 15. Two-step sign-in (MFA)

Admins, finance managers and sales managers must use an authenticator app (Google Authenticator,
Microsoft Authenticator or similar) in addition to their password: they approve money or manage
users. Everyone else can turn it on under **Password and sign-in** in the user menu.

* **Setting it up.** At their first sign-in (or the first after upgrading to 1.2.0) the dashboard
  shows the set-up instead of the workspace: scan the QR code, type one code, then save the ten
  **recovery codes** (copy or download). Each recovery code signs in once without the phone.
* **Lost phone.** Sign in with a recovery code, then *Password and sign-in › New recovery codes*
  (or turn MFA off and on again to move to a new phone, where the role allows). Without recovery
  codes, an admin uses **Users › Reset two-step** after checking it is really that person; they
  are signed out everywhere and set it up again at the next sign-in.
* **The last admin locked out.** On the server:
  `docker compose -f deploy/compose.yaml --env-file deploy/.env exec api python -m app.admin reset-mfa --email you@company.com`.
* **Wrong codes** count towards the normal lockout (5 attempts, 15 minutes; **Users › Unlock**).
  Codes depend on the phone's clock: set it to automatic time.
* **The key.** `FLOWOPS_MFA_KEY` in `deploy/.env`: every user's secret is derived from it and a
  random value per enrolment; the database alone holds no usable secret. Keep it with the backup
  of `deploy/.env`. Changing it ends every enrolment (everyone sets MFA up again).

## 16. Off-site copies

Backups on the same disk do not survive losing the disk. The `offsite` service copies every new
backup, **encrypted on this server**, to S3-compatible storage, checks the copy and keeps
`FLOWOPS_OFFSITE_KEEP_DAYS` (30) days there. It is idle until configured; System health warns
until it is.

1. Create a bucket and a key that may only read and write that bucket:
   * **Backblaze B2**: a private bucket and an application key for it.
     `FLOWOPS_OFFSITE_S3_PROVIDER=Other`, `FLOWOPS_OFFSITE_S3_ENDPOINT=https://s3.<region>.backblazeb2.com`.
   * **Cloudflare R2**: a bucket and an API token with object read & write on it.
     `PROVIDER=Cloudflare`, `ENDPOINT=https://<account id>.r2.cloudflarestorage.com`.
   * **AWS S3 (Mumbai)**: a bucket and an IAM user limited to it. `PROVIDER=AWS`,
     `REGION=ap-south-1`, no endpoint.
2. In `deploy/.env` set `FLOWOPS_OFFSITE_REMOTE=<bucket>/<folder>` and the
   `FLOWOPS_OFFSITE_S3_*` values, then `docker compose ... up -d` (api, worker and offsite pick them
   up).
3. **Store `FLOWOPS_OFFSITE_PASSPHRASE` somewhere other than this server** (a password manager the
   owner controls). Without it the copies cannot be read; with the server gone, it is the only key.
4. Run `./deploy/backup-now.sh`, then
   `docker compose ... exec offsite /bin/sh /opt/flowops/offsite.sh now`: System health shows
   "Off-site copies: OK" and the file. `offsite.sh list` lists what is stored.

**Restore from an off-site copy** (also on a new server, after `install.sh` and copying the old
`deploy/.env` with its passphrase): `./deploy/restore.sh --from-offsite latest` (or a file name
from `list`). It downloads and decrypts the copy into `deploy/backups/offsite-…` and restores it
like section 6. **Practise this every quarter**: a backup nobody has restored is a hope, not a
backup. healthchecks.io's backup check (section 13) is pinged only after a backup is off-site.

## 17. Data retention and erasure (DPDP Act)

India's Digital Personal Data Protection Act, 2023 applies to the people in your customer
records. FlowOps keeps what the business needs and clears the rest:

* **Every night**, after the backup, free text older than `FLOWOPS_RETENTION_TEXT_DAYS` (365) is
  cleared: what people typed in requests, tool arguments and results, model outputs, error texts;
  email bodies after `FLOWOPS_RETENTION_EMAIL_DAYS` (90). System health shows the last run.
* **Kept**: orders, invoices, payments, refunds, credit notes and the audit trail, which Indian
  tax and company law requires for 8 years. The audit trail masks emails and phones, and (since
  1.2.0) contact names, when each row is written; it is never edited, so its hash chain stays
  verifiable.
* **Erasure on request.** When a person asks to be erased: **Customers › the company › the
  contact › Erase personal data** (admins). Give the reason (e.g. the request's reference) and
  type their name. Their name, email and phone are replaced with "[erased]" everywhere FlowOps
  holds free text, and the contact becomes "Erased contact #N". It cannot be undone; the audit
  trail records who did it and why, without the data.
* **Backups** still contain the old data until they age out (14 days locally,
  `FLOWOPS_OFFSITE_KEEP_DAYS` off-site). Say so if someone asks; do not edit backups.

## 18. Opening balances

When you start, invoices that are still unpaid in Tally or Zoho can be brought in so payments for
them are recorded and matched in FlowOps: **Finance › Invoices › Import open invoices** (finance
managers and admins). Export the outstanding invoices as CSV with the columns
`external_number, customer, issue_date, due_date, total, amount_paid` (Tally/Zoho names such as
*Invoice No*, *Party Name*, *Bill Amount*, *Received* are understood). The customer must exist
first (section 4's import). Each row becomes an invoice for the amount still to collect, marked
"Opening balance" with your accounting number; a payment whose memo names that number is matched
automatically. Refunds and credit notes for these invoices stay in the accounting software. An
import adds every row or none: the preview lists each row's problems.

## 19. Public demo and website form

Both are off unless switched on in `deploy/.env`, then `docker compose ... up -d` again.

**The website enquiry form** (`FLOWOPS_PUBLIC_ENQUIRIES_ENABLED=true`): `POST /api/v1/public/enquiries`
stores a visitor's request; the worker turns it into a lead and a draft quote at list price, or
holds it for a person when the company is uncertain (an escalation for sales reps). A person checks
and issues the quote; nothing is offered, discounted or ordered by itself. A form on another site
must be listed in `FLOWOPS_PUBLIC_CORS_ORIGINS` (exact `https://` origins). Limits: 5 an hour per
address, 100 a day in total.

**The public demo** (`FLOWOPS_DEMO_MODE=true`) is for a **server and database of its own**, never a
real install: visitors enter as guests with one click, and every `FLOWOPS_DEMO_RESET_HOURS` hours
(UTC, default 6) the worker deletes everything they did and loads the sample company again, dated
today. Staff accounts, the catalog, policies and website enquiries are kept.

1. Install as in section 2 on a fresh server with `FLOWOPS_DEMO_MODE=true` in `deploy/.env` from
   the start. At start-up, `python -m app.demo sync` (the `migrate` service) marks the still-empty
   database as a demo and loads the sample data. If the database already holds records it refuses
   and the stack does not start: that is the guard against wiping a real install.
2. Check: `docker compose -f deploy/compose.yaml --env-file deploy/.env run --rm migrate sh -c
   "cd backend && python -m app.demo status"` prints "this database is a demo" and the next reset.
3. Optional: a model for the AI configurations (section 9). Guests' model runs are capped at
   `FLOWOPS_DEMO_AI_RUNS_PER_HOUR` per address (10) and `FLOWOPS_DEMO_AI_RUNS_PER_DAY` in total
   (100); `0` means guests use the rules engine only. Set a spending limit at the provider as well.
4. Restore the sample data now instead of at the next scheduled time:
   `... run --rm migrate sh -c "cd backend && python -m app.demo reset"`.

To end the demo, set `FLOWOPS_DEMO_MODE=false` and start again: the marker is removed, guests are
signed out, and this database can never be reset again. Backups (section 5) work as usual, but a
demo has nothing worth keeping.

## 20. What this deployment does not do

* One server: no high availability. If the server is down, FlowOps is down; recovery is a restore
  (section 6). For more, run PostgreSQL as a managed service and several API servers behind a
  load balancer (the rate-limit counters already live in PostgreSQL, so they are shared).
* No single sign-on (OIDC/SAML); accounts are email + password (+ authenticator app for
  approvers and admins) managed by an admin.
* No payment-provider integration: refunds are paid from the bank and recorded by UTR
  (section 11); connecting RazorpayX or similar is development work.
* No SMS or WhatsApp notifications, and no per-person email preferences yet.
* No error tracking service (Sentry/GlitchTip); errors are in the JSON logs.
