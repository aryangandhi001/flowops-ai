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
- only one model was measured, a 3B model chosen because it runs on the laptop. A stronger model
  would probably lift B more than C, so the 64-point gap is not a constant;
- A's citable result is from an older commit than B's and C's (§12.16).

Phase 7 (hardening) is done (Chapter 13 §13.11). The dashboard (Phase 8) exists but has not been run in a real browser by a test. Docker images and CI exist since Phase 9 (the Docker path runs in CI only). One more caveat on the numbers: held-out SAL-040 became unpassable after the D7 lead rule; it failed under all three configurations, so the paired comparison is unchanged (Chapter 12 §12.16).
Chapter 1 §1.7 is the authoritative status list.

**What the final review found** (`docs/reports/final-review.md`): no critical issue; four important
ones, all fixed (an approval detail readable by any signed-in user; route authorization not checked
for new routes; the run-level verifier's mismatch detection untested; headline numbers quoted by
hand). Nine minor issues remain and are the rows below: SAL-040, no production deployment, no
real-browser dashboard test, no escalation resolution in the UI, no rate limiting and
development auth, entry points not unit-tested, retrieval not used in prompts, handbook build not
in CI, DOCX checked only structurally.

## 18.2 Current limitations

| Limitation | Why it exists | Impact | Acceptable for MVP? | Improvement | Cost of improving |
|---|---|---|---|---|---|
| Synthetic data and a self-designed benchmark | No real customers; privacy | Results may not transfer to real businesses; author bias in scenarios | Yes, if stated in every report | External scenario authors; real anonymized cases | Access to real data; time |
| Simulated payout gateway | No real payment integration | Real providers have webhooks, partial failures, settlement delays not modelled | Yes | Integrate a sandbox provider | Integration work; asynchronous callbacks |
| Development authentication (no passwords) | Focus on authorization logic, not identity | Unusable for real exposure | Yes, locally; returns 404 in prod mode | OIDC with an identity provider; MFA | New dependency; token refresh flows |
| No per-user rate limiting | MVP scope | One user can exhaust LLM budget or API capacity | Locally, yes | Token bucket at the API layer | Small; needs shared state across workers |
| Single currency, flat 18 % GST | Scope | Not usable for multi-currency or real tax rules | Yes | Currency per document, FX, tax engine | Significant model and arithmetic changes |
| One invoice per order (no instalments) | Simplicity; it is also the duplicate-invoicing guard | Partial invoicing impossible | Yes | Invoice schedules with their own uniqueness rules | Redesign of the invoice idempotency rule |
| Idempotency keys never expire | Kept for the life of the run row | Unbounded growth | Yes at this scale | Retention window | Small |
| Audit log tamper-evident, not tamper-proof | Superuser can rewrite the chain | Insider with superuser access is undetectable | Yes | Anchor chain heads externally | Small to moderate |
| Single global audit hash chain (planned) | Simplicity | Serializes audit inserts; contention at scale | Yes | Per-entity or per-partition chains | Verification becomes more complex |
| Local environment differs from CI/Docker | No Docker locally | "Works on my machine" risk, reduced: a clean-clone run and CI found three hidden dependencies (Chapter 17 §17.2) | Yes: same checks in both, shared DB init script, pinned toolchain | Docker locally when available | — |
| No production deployment | Out of MVP scope | Nothing is proven about TLS, real auth, backups or scaling | Yes | Chapter 17 §17.7 | Significant |
| Synchronous runs, sync DB driver | Simplicity | Long LLM runs hold HTTP workers | Yes at low concurrency | Job queue or async | Complexity; harder tracing |
| Development model is a 3B quantized model | 4 GB GPU (D3) | Misses negated preferences; same input can give different answers at temperature 0 (§6.10) | Yes: every task has a deterministic fallback and decides nothing | Stronger open model for benchmarks (Phase 6) | Cloud GPU time |
| Retrieval evaluated on 60 queries written by the documents' author | Small synthetic corpus | Method differences are a few queries each; possible author bias | Yes, stated in the report | Independent labellers, more queries | Time |
| No reranker; hybrid RRF weak at rank 1 on paraphrases (0.214) | Not built yet | First retrieved chunk is often not the best | Yes; top-5 recall is 0.900 | Cross-encoder reranker, weighted fusion, measured on the same set | Extra model call per query |
| Grounding checks are string checks | Cheap and deterministic | A sentence can be wrong without a wrong id or amount | Yes, combined with closed schemas | LLM-judge or entailment check (measured) | Cost, a second model |
| Prompt caching not enabled | Not needed for a local model | Repeated 619-token system prompts are re-processed | Yes locally | Cache breakpoints on paid providers | Small |
| Retrieved policy text is not used in prompts | Phase 5 kept explanations template- and fact-based; the benchmark comparison relies on retrieval being unused | Explanations cannot cite policy wording | Yes | Put top-k reviewed chunks with citations into `explain` (Ch. 7 §7.9), then re-measure | Moderate; needs a new benchmark run |
| Entry points not unit-tested (`seed/__main__`, benchmark CLI, worker main loop) | Exercised by `make seed`, the benchmark runs and the worker tick test instead | A CLI flag regression could go unnoticed until used | Yes | Small CLI tests | Small |
| Handbook build not in CI | Needs pandoc and headless Chromium | A broken diagram is caught only by the local `make handbook` QA | Yes | A manual CI workflow | Small |
| Dashboard not tested in a real browser; no screenshots | No browser automation tool was connected while it was built | A rendering bug that jsdom does not show could ship | Yes, for a local MVP | Playwright tests for the run timeline and approval flow; screenshots for Chapter 15 | Small; adds a browser download (~150 MB, on D:) |
| Escalations cannot be resolved from the dashboard | No `resolve_escalation` tool yet; a resolution is a write and must go through the executor | People see the queue but resolve elsewhere | Yes | A tool + `POST /escalations/{id}/resolve` (`04` §2.5) | Small |
| Benchmark run with one local 3B model; A's citable run from an older commit | 4 GB GPU; each held-out split can be used clean only once (D6) | The C vs B gap may shrink with a stronger model; A vs C (10.7 points) carries a commit caveat | Yes, stated beside every result | A fresh held-out set, then B and C on a stronger model and A re-run on the same commit | Writing ~120 new scenarios; GPU time |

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

Development auth; no rate limiting; owner credentials are powerful and live in the same `.env` on
the development machine; ticket text typed by customers may contain PII that will reach the LLM
(redaction can only mask known patterns); no TLS locally. See the residual-risk column of Chapter 14
§14.5.

## 18.6 Scalability concerns

Not measured yet (no load tests). Expected first bottlenecks, by reasoning rather than
measurement: LLM latency per run, held HTTP workers under synchronous execution, audit-insert
serialization on a single chain, and outbox polling frequency. Each has a stated trigger for change
(Chapter 2 §2.13).

## 18.7 Future improvements and production evolution

In rough order of value for a real deployment: real authentication and rate limiting → Docker and
CI (done in Phase 9) → JSON access logs and metrics (done in Phase 7) → backups with point-in-time recovery → external audit
anchoring → async run execution or a job queue → integrations with a real payment sandbox, email
and a CRM → multi-currency and real tax → MCP server exposing the tools (`STRETCH`) → LoRA/QLoRA
fine-tuning of the `understand` step on dev-family scenarios only (`STRETCH`, leakage-controlled).

## 18.8 Interview questions for this chapter

1. *What is the weakest part of the project?* Today: nothing behaviour-level exists yet, so every
   AI claim is design. Structurally: a self-authored benchmark and development-only authentication.
2. *Is the design over-engineered?* For a toy, yes. For what the project sets out to show (that
   LLM-driven writes can be made safe, idempotent and auditable), each mechanism has a test or a
   metric that justifies it. The hash chain is the most debatable one.
3. *What would you change first before letting real users in?* Real authentication, rate limiting,
   TLS, secrets in a manager, backups. All are documented gaps, not surprises.
