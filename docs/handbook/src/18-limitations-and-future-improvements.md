# 18. Project Limitations and Future Improvements

> **Chapter status.** Final (Phase 10, 2026-11-21), aligned with `docs/reports/final-review.md`. This
> chapter is deliberately critical. A limitation listed here is not an excuse. It is a
> statement of fact with its impact, whether it is acceptable for an MVP, and what fixing it
> would cost.

## 18.1 The biggest limitation right now: measured on a small synthetic set with one small model

After Phase 6, the central question has a measured answer: on the 121 held-out scenarios, C
scored 87.6 %, A 76.9 % and B 23.4 %. B and C ran on the same local `qwen2.5:3b` (Chapter 12
§12.15). The limits of that answer are the main limitation now:

- the scenarios are synthetic and were written by the team that built the system (author bias,
  no real traffic);
- the headline numbers come from a 3B model chosen because it runs on the laptop. A later
  pre-registered run with `qwen2.5:7b` (§12.17) changed neither configuration's success rate,
  and the gap stayed 65 points, but that covers only two small models of one family;
- A's citable result is from an older commit than B's and C's (§12.16).

Phase 7 (hardening) is done (Chapter 13 §13.11). The dashboard is tested in a real browser (Playwright, since 2026-11-22). Docker images and CI exist since Phase 9, and a production stack with HTTPS, password sign-in, rate limits and tested backups since 2026-11-22 (Chapter 17 §17.7; verified in CI, not yet installed on a real server). One more caveat on the numbers: held-out SAL-040 became unpassable after the D7 lead rule; it failed under all three configurations, so the paired comparison is unchanged (Chapter 12 §12.16).
Chapter 1 §1.7 is the authoritative status list.

**What the final review found** (`docs/reports/final-review.md`): no critical issue; four important
ones, all fixed (an approval detail readable by any signed-in user; route authorization not checked
for new routes; the run-level verifier's mismatch detection untested; headline numbers quoted by
hand). It also listed nine minor issues; seven of them were fixed on 2026-11-22 (see "Resolved" below
the table). SAL-040 and retrieval-not-in-prompts remain, on purpose.

## 18.2 Current limitations

| Limitation | Why it exists | Impact | Acceptable for MVP? | Improvement | Cost of improving |
|---|---|---|---|---|---|
| Synthetic data and a self-designed benchmark | No real customers; privacy | Results may not transfer to real businesses; author bias in scenarios | Yes, if stated in every report | External scenario authors; real anonymized cases | Access to real data; time |
| Payouts are recorded by hand (manual mode, Phase 12); development and the benchmark use a simulated gateway | No bank or payment-provider API; the owner chose manual payouts (2026-11-22) | Finance makes each transfer in the bank's own portal and types the UTR; a payout API's webhooks, partial failures and settlement delays are not modelled | Yes for a small team | A bank or payout-provider API behind the same `PayoutGateway` interface | Integration work; asynchronous callbacks; a provider contract |
| Email + password accounts (TOTP MFA for approvers and admins since Phase 13), no single sign-on | Owner decision for the first deployment (2026-11-21); admins create accounts | Each organisation's identity provider is not used; a person enrolling MFA right after a reset proves only their password | Yes for a small team | OIDC with an identity provider; WebAuthn passkeys | New dependency; token refresh flows |
| Password-reset requests are not timing-equalised | The request path inserts a token and an email only for a real account | A careful attacker might measure which emails have accounts; the answer itself never differs, and per-IP and per-account limits slow it (§14.10) | Yes | Queue every request and do the work in the worker | Small |
| Email depends on the operator's SMTP account | FlowOps sends through a provider (Zoho, Google Workspace, SES, Brevo), it does not run a mail server | Without SMTP there are no notifications, alerts or self-service resets (System health says so) | Yes | — | — |
| Fixed one-minute rate-limit windows | Simple, one upserted row per client | Up to 2× a limit across a window boundary; a flood from many IPs needs an upstream filter | Yes | Sliding window or token bucket; a CDN/WAF in front | Small / a service |
| Single currency, flat 18 % GST | Scope | Not usable for multi-currency or real tax rules | Yes | Currency per document, FX, tax engine | Significant model and arithmetic changes |
| One invoice per order (no instalments) | Simplicity; it is also the duplicate-invoicing guard | Partial invoicing impossible | Yes | Invoice schedules with their own uniqueness rules | Redesign of the invoice idempotency rule |
| Idempotency keys never expire | Kept for the life of the run row | Unbounded growth | Yes at this scale | Retention window | Small |
| Audit log tamper-evident, not tamper-proof | Superuser can rewrite the chain | Insider with superuser access is undetectable | Yes | Anchor chain heads externally | Small to moderate |
| Single global audit hash chain (planned) | Simplicity | Serializes audit inserts; contention at scale | Yes | Per-entity or per-partition chains | Verification becomes more complex |
| Local environment differs from CI/Docker | No Docker locally | "Works on my machine" risk, reduced: a clean-clone run and CI found three hidden dependencies (Chapter 17 §17.2) | Yes: same checks in both, shared DB init script, pinned toolchain | Docker locally when available | — |
| One server, no high availability | Owner decision: one Linux server with Docker (Chapter 17 §17.7) | Server down = FlowOps down; recovery is a restore that can lose up to a day (nightly dumps) | Yes for a small team | Managed PostgreSQL with point-in-time recovery; two or more API servers behind a load balancer | Moderate; hosting cost |
| Off-site copies need the owner's bucket and passphrase (built in since Phase 13) | The stack cannot create the owner's storage account | Until configured, losing the disk loses the backups (System health warns) | Yes once configured | Point-in-time recovery (WAL archiving) for less than a day of loss | Moderate |
| Old audit rows keep contact names; erasure cannot edit them | The hash chain is immutable by design; names were masked only from Phase 13 on | A contact erased on request still appears by name in audit rows written before 1.2.0 | Yes: audit records are a lawful-retention case, documented (§14.12) | Re-chaining under a documented migration, or per-row keys deleted on erasure (crypto-shredding) | High; changes the chain's verification |
| Not yet installed on a real server and domain | Needs the owner's server and DNS name | TLS issuance from a public CA is proven only by Caddy's design, not by this project (CI uses Caddy's internal CA for `localhost`) | Yes: one command when the server exists | Run `./deploy/install.sh` on the server | Minutes |
| Synchronous runs, sync DB driver | Simplicity | Long LLM runs hold HTTP workers | Yes at low concurrency | Job queue or async | Complexity; harder tracing |
| Development model is a 3B quantized model | 4 GB GPU (D3) | Misses negated preferences; same input can give different answers at temperature 0 (§6.10) | Yes: every task has a deterministic fallback and decides nothing | Stronger open model for benchmarks (Phase 6) | Cloud GPU time |
| Retrieval evaluated on 60 queries written by the documents' author | Small synthetic corpus | Method differences are a few queries each; possible author bias | Yes, stated in the report | Independent labellers, more queries | Time |
| No reranker; hybrid RRF weak at rank 1 on paraphrases (0.214) | Not built yet | First retrieved chunk is often not the best | Yes; top-5 recall is 0.900 | Cross-encoder reranker, weighted fusion, measured on the same set | Extra model call per query |
| Grounding checks are string checks | Cheap and deterministic | A sentence can be wrong without a wrong id or amount | Yes, combined with closed schemas | LLM-judge or entailment check (measured) | Cost, a second model |
| Prompt caching not enabled | Not needed for a local model | Repeated 619-token system prompts are re-processed | Yes locally | Cache breakpoints on paid providers | Small |
| Retrieved policy text is not used in prompts | Phase 5 kept explanations template- and fact-based; the benchmark comparison relies on retrieval being unused | Explanations cannot cite policy wording | Yes | Put top-k reviewed chunks with citations into `explain` (Ch. 7 §7.9), then re-measure | Moderate; needs a new benchmark run |
| Benchmark run with small local models (3B; a 7B check in §12.17); A's citable run from an older commit | 4 GB GPU; each held-out split can be used clean only once (D6) | Much larger models are unmeasured (the 7B left the C vs B gap unchanged); A vs C (10.7 points) carries a commit caveat | Yes, stated beside every result | A fresh held-out set, then B and C on a stronger model and A re-run on the same commit | Writing ~120 new scenarios; GPU time |

**Resolved on 2026-11-22 (Phase 11, production gaps).** A fresh install can now create products
and customers (CSV imports) and sell from lead to paid invoice with guided forms, checked in CI in
a real browser; the dashboard was rebuilt to a professional standard (Chapter 15); overload and
outages give fast typed answers (§13.12); releases are versioned and dependencies scanned.

**Resolved in Phase 12 (2026-11-27/28, release 1.1.0).** Refunds in production are real: finance
pays from the bank and records the UTR, and a production server refuses the simulator (§11.8,
gap P2). Approvers, escalation queues and finance are emailed, and people can reset a forgotten
password by email link (§13.14, §14.10, gap P5). Admins are alerted when a backup fails, the
worker stops, events die, payouts are overdue or a disk fills, and healthchecks.io alerts when the
server goes silent (§13.13, gap P7).

**Resolved in Phase 13 (2026-11-28, release 1.2.0).** Approvers and admins sign in with an
authenticator app (§14.11, P11); every backup is encrypted and copied off the server, with a
restore drill from the copy in CI (§13.15, P13); free text has a one-year lifetime and a contact's
personal data can be erased on request without touching the audit chain (§14.12, P10); invoices
still open in the accounting software can be imported as opening balances (§11.9). Still open: the
install on the owner's server and domain, single sign-on, a bank or payout-provider integration,
high availability.

**Resolved on 2026-11-22 (production-readiness pass, PR #2).** The final review's minor items
M2-M6, M8 and M9 were fixed, not just recorded: production deployment stack (M2), real-browser tests
and screenshots (M3), escalation resolution (M4), password sign-in and rate limiting (M5),
entry-point tests (M6), handbook build in CI (M8), DOCX opened in LibreOffice (M9). Two items are
kept on purpose: SAL-040 (M1: editing a frozen held-out scenario would invalidate the benchmark)
and retrieval in prompts (M7: it would change the benchmarked system). The new tests found two
real bugs, both fixed with regression tests: the audit list failed (500) once it held sign-in rows,
and re-running the seed moved number sequences backwards, which could reissue a refund number whose
payout had already committed at the gateway (the gateway would then replay the old payout for a
new refund).

## 18.3 Technical debt (known, tracked)

- **Module rules are machine-checked since Phase 7** (seven import-linter contracts in
  `make lint`). Rules that cannot be written as import contracts (e.g. "workflows use services only
  for reads") are still conventions; Config A's playbooks import service modules that also contain
  write functions.
- **The architecture documents run ahead of the code**, and once the code ran ahead of the docs
  (several write-backs on 2026-11-13, listed in `PROGRESS.md`). Keeping them in step is a manual
  discipline, partly automated by the RBAC parity test and the generated appendices.
- **Enum CHECKs are verified by definition comparison** plus three violation samples, not one
  violation test per constraint (a conscious trade-off, recorded in DEVLOG).
- **The policy catalog duplicates shape knowledge** between `catalog.py` and the YAML values. The
  catalog validates the YAML, so drift fails loudly, but there are two places to edit.
- **Hard-coded thresholds in tests** (e.g. counts of constraints) must be updated when the schema
  changes. A failing count test is useful, but it is friction.

## 18.4 Architectural weaknesses (honest assessment)

- **The monolith is a single failure domain.** A crash or a bad deploy takes down all three
  departments together.
- **PostgreSQL is a single point of failure** and the only scaling path is vertical until read
  replicas or partitioning are introduced.
- **A heavy design for a small system.** Three-level idempotency, hash-chained audit, a transactional
  outbox and payload-bound approvals are a lot of machinery for a synthetic company. The
  justification is that the project exists to demonstrate and measure these controls. In a real
  small business, some of it (the hash chain, for example) might not earn its cost.
- **The benchmark's comparison could favour the author's architecture** through scenario choice,
  even with pre-registration. Pre-registration fixes the metrics, not the scenario selection.

## 18.5 Security gaps

No single sign-on (MFA covers approvers and admins since Phase 13); owner credentials are powerful and live in `deploy/.env` on the server
(mode 600, root-only) and in the development `.env`; names and postal addresses typed by customers
reach a hosted LLM once one is enabled (contact details are masked first, but only by pattern,
§14.7); the running site has no automatic attack scan and has not been tested by an outsider; image
digests are not pinned (images are scanned by Trivy in CI since Phase 11, the Python code by bandit
since 2026-12-21). See the residual-risk column of
Chapter 14 §14.5.

## 18.6 Scalability concerns

**Measured for reads since Phase 11** (§13.12, RUNBOOK §10): one small server with 2 API workers
answered 145–183 dashboard reads per second at 10–40 concurrent users with p95 under 400 ms, and
refused overload with `503` + `Retry-After` instead of hanging. Not measured: write-heavy load and
workflow runs at volume. Expected bottlenecks there, by reasoning: LLM latency per run, HTTP
workers held by synchronous run execution, audit-insert serialization on a single chain, and
outbox polling frequency. Each has a stated trigger for change (Chapter 2 §2.13).

## 18.7 Future improvements and production evolution

In rough order of value for a real deployment: password sign-in, rate limiting, a production
stack with HTTPS and backups (done 2026-11-22) → Docker and CI (done in Phase 9) → JSON access logs
and metrics (done in Phase 7) → two-step sign-in (done in Phase 13) → single sign-on (OIDC) → point-in-time recovery and
off-site backups → external audit anchoring → async run execution or a job queue → email
notifications, alerting and manual payouts (done in Phase 12) → a bank or payout-provider API and
a CRM integration → multi-currency and real tax → MCP server exposing the tools (`STRETCH`) → LoRA/QLoRA
fine-tuning of the `understand` step on dev-family scenarios only (`STRETCH`, leakage-controlled).

## 18.8 Interview questions for this chapter

1. *What is the weakest part of the project?* The benchmark's scenarios were written by the same
   people who built the system, so its numbers may not carry over to real customers' wording. The
   second: it has never served real traffic, so production behaviour is shown only by tests in CI.
2. *Is the design over-engineered?* For a toy, yes. For what the project sets out to show (that
   LLM-driven writes can be made safe, idempotent and auditable), each mechanism has a test or a
   metric that justifies it. The hash chain is the most debatable one.
3. *What would you change first before letting real users in?* Password and two-step sign-in, rate
   limits, HTTPS and tested backups are already there. Next: an outside security test of the running
   system, single sign-on, secrets in a manager instead of a file on the server, and an agreement
   with the LLM provider about personal data, because masking cannot catch names.
