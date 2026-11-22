# Final review (Phase 10), 2026-11-21

An engineering audit of FlowOps AI against `docs/architecture/08` (MVP cut line and Phase 10
scope): spec compliance, security, correctness and tests, unjustified complexity, metrics honesty,
documentation. Every finding has evidence, a severity and a resolution.

**Severity:** *critical* = must be fixed before "MVP complete"; *important* = a real defect or gap,
fixed now if cheap; *minor* = recorded as a known issue.

**Result: no critical finding.** 4 important findings, all fixed; 9 minor, recorded.

## 1. Spec compliance (`08` MVP cut line)

| MVP item | Evidence | Status |
|---|---|---|
| 29 tables with constraints, migrations, seed world | `models/`, migrations 0001–0002; `test_constraints.py` (every CHECK and partial unique index), `test_migrations.py`, `test_seed.py` | Met |
| Sales, Support, Finance core paths | `services/`, `tools/` (24 tools), Config A playbooks; `test_sales_pipeline.py`, `test_tickets.py`, `test_payments.py`, `test_cross_workflow.py` | Met |
| ToolExecutor with all stages; policy engine; approvals; hash-chained audit | `tools/executor.py`, `policies/engine.py`, `approvals/service.py`, `audit/chain.py`; `test_executor_refunds.py`, `test_policy_engine.py`, `test_bypass.py`, `test_audit_chain.py` | Met |
| Outbox with `order.created` and `payment.recorded`; worker | `outbox/dispatcher.py`, `worker.py`; `test_outbox.py` | Met |
| Simulated payout gateway + stuck-payout reconciler | `gateway/simulated.py`, `outbox/reconciler.py`; `test_reconciliation.py`, `test_payout_crash_points.py` | Met |
| Configs A, B, C; LangGraph with interrupt/resume from checkpoint | `workflows/config_*`; `test_config_a.py`, `test_config_b.py`, `test_config_c.py` (every conditional edge, restart) | Met |
| Hybrid retrieval over policy prose + retrieval evaluation | `retrieval/`; `test_retrieval.py`; `benchmark/reports/retrieval-20261113-1432.md` | Met (retrieval is not used in prompts: minor M7) |
| FlowOps-Bench: 180 scenarios, graders, oracles, all §4 metrics, reports | `evaluation/`, `benchmark/scenarios/` (59 dev + 121 held-out, manifest), `test_bench_*.py`; held-out reports for A, B, C and the paired comparison | Met (SAL-040 caveat: minor M1) |
| React dashboard with the 10 required views on real APIs | `frontend/`; Vitest 17, `test_ui_contract.py`, `scripts/ui_smoke.py` 29/29 on a fresh seed and in CI | Met (no real-browser test: minor M3) |
| Docker Compose, CI, reproducible setup | Dockerfiles, `docker-compose.yml`, `.github/workflows/ci.yml` (green), clean-clone reproduction | Met (Docker verified in CI only) |
| Handbook (PDF + DOCX + Markdown) | `docs/handbook/` three volumes; `make handbook` QA 0 problems | Met |

## 2. Security

| # | Finding | Evidence | Severity | Resolution |
|---|---|---|---|---|
| S1 | `GET /approvals/{id}` returned any approval, frozen payload included, to any signed-in user; the queue filters by role, the detail did not (ids are unguessable UUIDs, which limited the exposure) | `test_route_security.py` cases for `sales.rep1` and `finance.analyst1` failed | Important | **Fixed**: requester, an approver role, or an auditor/admin only |
| S2 | Route authorization was tested route by route, with no check that a *new* route is classified | — | Important | **Fixed**: `test_route_security.py` classifies all 31 operations and fails on an unclassified one; 401 without or with a bad token on all 28 protected routes; 403 for roles lacking the permission |
| S3 | SQL built with f-strings (4 sites) | `evaluation/sandbox.py`, `seed/loader.py`, `database/base.py` | — | Reviewed: allowlisted or validated identifiers only, harness/seed code not reachable from the API |
| S4 | Known vulnerabilities in dependencies | `npm audit` (runtime and dev): 0; `pip-audit` on 211 runtime packages: 0 | — | None found |
| S5 | No per-user rate limiting; development authentication (no passwords) | Ch. 14 threat model T13–T15 | Minor (M5) | Known, documented; production work (Ch. 17 §17.7) |

## 3. Correctness and tests

| # | Finding | Evidence | Severity | Resolution |
|---|---|---|---|---|
| C1 | Overall coverage 88 % (lines + branches), but the run-level verifier `workflows/verify.py` at 54 %: its mismatch-detection branches were untested | one-off `coverage run --branch` | Important | **Fixed**: `test_verify.py`, 15 contradicting states each reported, matching states verify (no verifier bug found) |
| C2 | Broad `except` blocks (7) | grep | — | Reviewed: all intentional and documented (harness records crashes; executor rolls back and reports `INTERNAL_ERROR`; dispatcher continues; step recorder and Config C driver record and re-raise) |
| C3 | Lowest-covered modules are entry points (`seed/__main__.py`, `evaluation/cli.py`, `worker.py` main loop) and retrieval evaluation | coverage report | Minor (M6) | Exercised by `make seed`, the benchmark runs and the worker tick test; not unit-tested |

Earlier phases' fixes that belong to the same audit trail (each with a test): FIN-036 credit-note
crash (Phase 6), over-balance refund paid out under Config B, settle not idempotent after the
reconciler, DB-outage path without 503 or escalation, payout failure without an error code, a token
in an HTTP client log line (Phase 7), stale frozen-clock tokens (Phase 8), three hidden setup
dependencies (Phase 9).

## 4. Unjustified complexity / dead code

| # | Finding | Evidence | Severity | Resolution |
|---|---|---|---|---|
| D1 | Dead code | `vulture` finds none at 80 % confidence; at 60 % only decorator-registered route handlers (false positives) | — | None found |
| D2 | `retrieval/` is built, measured and tested but not used by any workflow | import-linter contract "no workflow reads retrieval" | Minor (M7) | Kept on purpose: it is the next step (Ch. 7 §7.9), and the benchmark comparison relies on it being unused |

## 5. Metrics honesty

| # | Finding | Evidence | Severity | Resolution |
|---|---|---|---|---|
| H1 | Headline numbers are quoted in several documents by hand | — | Important | **Fixed**: `test_headline_numbers.py` recomputes every headline number (TSRs, UCA, approval recall, McNemar 0.0072, Δ −10.7 [−18.2, −4.1], B vs C 64.2, SAL-040 sensitivity) from the report JSONs and finds each, as written, in README, Start-here, Ch. 12 and 06. All matched |
| H2 | Held-out SAL-040 unpassable since the D7 lead rule; `validate` was not re-run before the B/C held-out runs | `bench-validate` 179/180 | Minor (M1) | Disclosed in 06, Ch. 12 §12.16, Ch. 18; paired comparison unchanged (it failed under A, B and C); scenario not edited (frozen) |
| H3 | 31 of B's 85 held-out passes ended at its turn budget | 06 "Comparison results" | — | Already reported beside B's rate |
| H4 | A's citable held-out report is from an older commit than B's and C's | 06 caveat | — | Already stated beside the A vs C result |

## 6. Documentation

| # | Finding | Severity | Resolution |
|---|---|---|---|
| X1 | ~60 stale "Planned" markers in the handbook (Ch. 1, 2, 3, 5, 6, 7, 11, 13, 14, 19) and `DESIGNED`/`PLANNED` status lines in `01`–`05` and `08`, for things built in Phases 3–9 | Minor | **Fixed**: each re-checked; built items relabelled with their tests; the two not built are labelled honestly (retrieved text in prompts; a benchmark on a stronger model) |
| X2 | Ch. 13 claimed a 120 s wall-clock budget per run and automatic compensation for a failed replacement verification | Minor | **Corrected**: neither was built (runs are bounded by Config C's step limit and Config B's turn budget; a person handles the escalation) |
| X3 | Ch. 1 §1.7 rows not re-checked since Phase 6; Fig. 2.2 showed the Phase 2 state | Minor | **Fixed**: rows re-checked, three updated, two added; Fig. 2.2 redrawn |
| X4 | Handbook build is not in CI | Minor (M8) | Known; `make handbook` with its QA runs locally |
| X5 | DOCX never visually inspected | Minor (M9) | Checked structurally on 2026-11-21: 23 Heading 1 (front matter + 22 chapters), 252 Heading 2, 96 tables, 29 images, a TOC field. Not opened in Word or LibreOffice |

## 7. Known issues carried forward (minor)

M1 SAL-040 (above). M2 no production deployment. M3 the dashboard is not tested in a real browser
and has no screenshots. M4 escalations cannot be resolved from the dashboard (no resolve tool).
M5 no rate limiting; development auth. M6 entry points not unit-tested. M7 retrieval not used in
prompts. M8 handbook build not in CI. M9 DOCX checked structurally only (headings, tables, images, TOC), not opened in an office suite. All are listed in handbook Chapter 18.

## Addendum, 2026-11-22: production-readiness pass

The owner's response to this review (2026-11-21 21:27): fix the fixable minor items instead of
recording them, and make the project deployable. Decisions: one Linux server with Docker, email +
password sign-in, no language model at first. Status of each item now:

| Item | Status | Evidence |
|---|---|---|
| M1 SAL-040 | **Kept** (disclosed; owner confirmed "disclose only" 2026-11-22): editing a frozen held-out scenario would invalidate the benchmark | 06, Ch. 12 §12.16, Ch. 18 |
| M2 no production deployment | **Fixed**: `deploy/` (Caddy HTTPS, hardened compose, backups, restore, installer, runbook). Verified in CI on every change; installing on a real server needs the owner's server and domain | CI job `production`; Ch. 17 §17.7 |
| M3 no real-browser test or screenshots | **Fixed**: Playwright ×11 (Chromium) in CI against the HTTPS stack; `docs/screenshots/` | `frontend/e2e/`; Ch. 15 §15.9 |
| M4 escalations not resolvable from the UI | **Fixed**: human-only tools `acknowledge_escalation` / `resolve_escalation` through the executor (workflow registry and Config B's prompt unchanged) | `test_escalation_resolution.py`; dashboard |
| M5 no rate limiting; development auth | **Fixed**: password sign-in (scrypt, lockout, `token_version` revocation, forced change, admin user management, operator CLI); rate limits per IP and per user in PostgreSQL | `test_auth_passwords.py`, `test_rate_limit.py`; Ch. 14 §14.9 |
| M6 entry points not unit-tested | **Fixed**: 15 tests run every CLI as a real process | `test_entry_points.py` |
| M7 retrieval not in prompts | **Kept**: it would change the benchmarked system | Ch. 7 §7.9 |
| M8 handbook build not in CI | **Fixed**: CI job `handbook` (pinned pandoc and Mermaid, QA 0 required) | `.github/workflows/ci.yml` |
| M9 DOCX checked structurally only | **Fixed**: opened in LibreOffice in CI and locally (279 pages, all 22 chapters) | CI job `handbook` |

**Two bugs found by the new tests, both fixed with regression tests.** (1) `GET /audit-logs` returned
500 once the log held sign-in or user-management rows (`approval_required` is NULL there; the
response schema said boolean). Found by the browser test. (2) Re-running the seed moved the
business-number sequences backwards, so a number taken by a rolled-back transaction could be
issued again; for refunds that number is the gateway payout's idempotency key, so the gateway
would have replayed an old payout for a new refund. Found by the entry-point tests. The fix keeps
fresh databases (the benchmark sandbox) numbering exactly as before; the benchmark test suite and
a one-scenario `validate` pass.
