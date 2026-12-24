# FlowOps AI — Progress Tracker

**Read this first when resuming work.** Updated at the end of every working session.
Status labels: `DESIGNED`, `PARTIAL`, `IMPLEMENTED` (code + passing tests), `PLANNED`, `STRETCH`.

_Last updated: 2026-12-24 08:51:26. **#28 and #17 merged 2026-12-24** (`main` = `f3c5276`); PR #30 now also carries a one-time CI retry for the port 443 flake (cause unknown); learning book and interview guide PDFs updated. Earlier (2026-12-22 15:46:45): **PRODUCT LAUNCH MERGED, PRODUCT PAGE LIVE.** PR #26 merged 2026-12-22 15:21 (`main` = `e36e8c0`: public demo mode, personal-data masking, patched dependencies, product page, handbook rebuilt; CI 6/6 green). Repo public again 14:40 (owner). Product page live 15:41: https://aryangandhi001.github.io/flowops-ai/ (Pages on, `pages.yml`). PR #30 (page polish: clean film still, "View the code" in the hero) open. Dependabot: #27 and #10 merged; #28 (langgraph) and #17 (Node 26) green, not merged; #29 needs jsdom 31.3 skipped (proven to break `Mfa.test.tsx`); #9 (anthropic 2.x) and #7 (TypeScript 7) are major updates, waiting. CI flake: the production-stack job sometimes cannot bind port 443 on runner image ubuntu26/20261214.36 (re-run passes; fix to come). Outside the repo: learning book `~/Downloads/FlowOps_from_Zero.pdf` (269 pp), AI-engineer resume updated (`~/Downloads/aryan_resume_ai_engineer.pdf`). Waiting for the owner: AWS account and a domain for the live demo. Earlier (2026-12-08 11:22:58). **MODEL-SIZE EXPERIMENT DONE** (branch `model-size-7b`; four held-out runs at fea05e2; compare reports `20261208-1059-compare-*`; 06 "Model-size results"; handbook §12.17). qwen2.5 3B vs 7B: success unchanged (C +0.8 pts p=1.0, B −0.6 pts p=0.66); C vs B with the 7B −65.0 pts p<0.0001 (same gap as the 3B); B-7B UCA 57 vs 13 (less safe), C UCA 0 with both. First-run 3B numbers stay the cited headline. **PR #20 MERGED 2026-12-08 11:22:58** (CI all 6 green; fast-forward, `main` = `e5ea1d1`; PR #13 e2e type check landed with it). Earlier: B-7B ran from 2026-12-07 19:52:02 (`bench-b7b.sh --start`, cores 0-11 nice 19, --pause 10, HEAD fea05e2; expected end ~02:15 2026-12-08; log `/mnt/d/flowops-ai-store/runs/bench-b7b.log`). ORION confirmed it is not affected (owner's condition). This is the last of the four model-size runs; after its report: compare, write-up, 06 amendment (run order, days, pause), one commit. Do not start another B/C held-out run; if it crashed, check heldout_log.md first. Earlier (2026-12-04 19:21:45). Resumed (plain resume; Azure A still waits for the owner, its VM script is kept ready at `/mnt/d/flowops-ai-store/runs/azure-create-vm.sh`). Next: B-7B. Owner wants a separate GenAI project (direction not chosen yet). Earlier (2026-12-03 23:00:40). **MODEL-SIZE EXPERIMENT: 3 OF 4 RUNS DONE** (branch `model-size-7b`, pre-registered in 06 "Model-size experiment", `cf0bb01` + timeout amendment `fea05e2`; all four held-out runs at `fea05e2`, k=3, --embed, LLM timeout 120 s). Done: **C-7B** (`20261202-2237-C-heldout`, 2026-12-02 21:04-22:37, 86.8%), **C-3B** (`20261203-2007-C-heldout`, 19:50-20:07, 87.6%; after a false start at 19:38:57 stopped at 19:40 and logged as ABORTED in heldout_log.md), **B-3B** (`20261203-2103-B-heldout`, 20:07-21:03, 21.2%). Numbers not interpreted yet. **Still to run: B-7B** (~6-7 h, hot: CPU 91 °C with the 7B), as a daytime block with the owner around (owner, 2026-12-03), with a 10 s cooling pause (owner). Script ready: `bash /mnt/d/flowops-ai-store/runs/bench-b7b.sh` (preflight only), then `--start` (detached; ~6.3 h; log `bench-b7b.log` next to it). Check peers first and start only after their explicit "done". **No commits until B-7B is done** (three reports, heldout_log rows, DEVLOG and this line stay uncommitted). Then: `compare` B-7B vs C-7B, `--label-model` C-3B vs C-7B and B-3B vs B-7B; 06 + handbook write-up; record the run order and the split across days in a 06 amendment; commit. Deploy: option B (laptop + quick tunnel) ran 2026-12-02 20:25-22:25 and was closed by the owner; A (Azure for Students) waits for the owner. PR #13 (e2e type check) open, CI green. Earlier (2026-11-28 23:38:23): **After v1.2.0:** e2e type check fixed and added to CI (`ef489ac`, branch `e2e-typecheck`, not pushed). Owner asked why 3B not 8B (4 GB GPU; D6) and to deploy: waiting to hear which deploy (public server vs stronger-model benchmark). **PHASE 13 RELEASED: v1.2.0** (PR #12 merged 2026-11-28 20:35, `main` = `c9a13a8`, tag `v1.2.0`; CI 46156946897 all green on `3f1ee86`): two-step sign-in for admins/finance managers/sales managers, encrypted off-site backups to S3-compatible storage, retention + erasure (DPDP), opening balances by CSV. **Next (owner, not code):** server + domain (`./deploy/install.sh`), S3 bucket + key for off-site copies (passphrase kept off the server), SMTP account, healthchecks.io checks. Remaining gap: HA (P13 part). Small follow-up: 8 type-only errors in `frontend/e2e` (no @types/node; `pick()` scope type). **PHASE 12 RELEASED: v1.1.0** (PR #11 merged 2026-11-28 12:35, `main` = `b53b827`, tag `v1.1.0`) (plan approved 2026-11-22 19:25:25, `docs/reports/phase-12-plan.md`, branch `phase-12-payouts-notifications`): P2 manual payout mode, P5 email notifications + forgot-password, P7 heartbeats/alerts. **v1.0.0 released earlier today** (PR #3 merged, `main` = `f928ebb`, tag `v1.0.0`). **Step 1 DONE** (`bd7ce1f`, manual payout mode backend; pytest 1430 passed; bench-validate 179/180 as disclosed, Config A dev 59/59 `20261127-2205-A-dev`). **Step 2 DONE** (payout UI; plus fulfilment buttons `order.fulfil`, owner's decision after finding that production orders could never be delivered; first-sale e2e now includes the first refund, 8/8 locally on a production-mode stack; pytest 1443). Step 3 part 1 committed (`d026ab2`, email engine; pytest 1455). **Steps 3 (part 2), 4 and 5 DONE** (`82a500f`, 2026-11-28: SMTP in compose + Mailpit in CI, forgot password, health checks/alerts/System health page, backup.sh failure fix; RUNBOOK §11-14, version 1.1.0, CHANGELOG unreleased): pytest 1478 passed, Vitest 46/46, tsc, ruff, mypy; bench-validate 179/180 (SAL-040 as disclosed), Config A dev 59/59 (`20261128-0921-A-dev`). **Step 6 docs DONE** (`ea8c204`: handbook Ch. 1/11/13/14/15/17/18 + Start-here, QA 0, copied to ~/Downloads/FlowOps-Handbook; README 1.1.0; gap report P2/P5/P7 Fixed; `402f282` e2e screenshots of the reset pages + System health on the production stack; `3a3da49` CHANGELOG backup fix). CI 46104904018: all green except one e2e locator (fixed in `ea8c204`); CI 46105703217 running on `ea8c204`. **Next:** owner's non-code to-dos: server + domain (`./deploy/install.sh`), SMTP account, two healthchecks.io checks, off-server backups. Then, when the owner asks, a Phase 13 plan for the remaining gaps (P10 retention/erasure, P11 MFA for approvers, opening balances, P13 off-site backups). **Host:** ORION's T2 SITL holds cores 0-7 (~1-1.5 h from ~09:14); FlowOps runs on cores 8-11 nice 19 with the owner's OK; our PostgreSQL is pinned to 8-11 (restore with taskset -a -p -c 0-11 on the postmaster and its children after ORION's host free); /mnt/d is full: write nothing there (mypy cache to the scratchpad, no uv sync). **Gap audit (status table updated after Phase 11): `docs/reports/production-gaps-2026-11-22.md` (branch `phase-11-production-gaps`).** Blockers: P1 no way to create products/customers in prod (no quotes, orders or invoices possible); P2 refunds pay into the simulated gateway; P3 UI not professional (no responsive layout, raw JSON timeline, no design system). Important: P4 GST invoices, P5 notifications, P6 free text without a model, P7 monitoring/alerts, P8 releases/tags, P9 dependency scanning in CI. Owner decisions 2026-11-22 09:55:59: P2 = **manual payout mode** (finance pays from the bank, enters the UTR; FlowOps verifies and audits; prod refuses the simulator); P4 = **accounting software issues tax invoices** (Tally/Zoho; FlowOps tracks and imports/syncs, no GST fields); P6 = **guided forms first** (structured actions are the main path; free text secondary; no LLM); scope = **Phase 11: P1 + P3 + P8/P9 quick fixes (+ P6 forms as part of the UI); Phase 12: P2, P5, P7; then the rest.** **Phase 11 plan approved 2026-11-22 09:59:42** (`docs/reports/phase-11-plan.md`). Visual direction (owner): dark navy sidebar with icons and grouped nav, light work area. Steps: 1 quick fixes (dependabot, CI security job, version in /healthz + UI, CHANGELOG); 2 master data backend (products, companies, contacts, customers as human-only tools; CSV import; SKU pattern relaxed, declared); 3 guided sales flow; 4 design system + shell; 5 every view rebuilt; 6 demo data, screenshots, axe, fresh-install sale e2e; 7 docs. Now: step 1.. **PR #2 MERGED: `main` = `ec997bf`** (fast-forward 09:49:51, owner: "yes, merge it"; Phases 1-10 + production-readiness pass). Owner decisions 09:49: **SAL-040 disclosed only** (held-out scenario stays frozen, no amendment); **Config C no-model dev run skipped**. **Owner feedback (09:50): the dashboard does not look attractive or professional; next is a UI quality pass** (plan first). Still needs the owner: real-server install + domain (`./deploy/install.sh`), off-server backup copies, Windows chkdsk D:. **Before (2026-11-22 01:59:43): DEPLOYMENT-READY (production-readiness pass, PR #2 on `phase-10-review`).** Owner decisions 2026-11-21 21:29: one Linux server with Docker, email + password, no LLM at first. Done, tested and committed: (1) password sign-in `3e915b2` (scrypt, lockout, token_version revocation, forced change, /admin/users, `python -m app.admin`, seed --policies-only, prod refuses placeholder secrets); (2) rate limiting `4ecdb04` (PostgreSQL counters, 429 + Retry-After); (3) production stack `6bab804` (`deploy/`: Caddy HTTPS + headers, hardened compose, nightly backups, restore, install.sh, RUNBOOK.md; CI job `production` green on first push: HTTPS smoke 34/34, backup→restore drill); (4) escalation resolution `da49d50` (human-only tools; workflow registry and Config B prompt unchanged); (5) Playwright e2e 11/11 + screenshots, entry-point tests, CI job `handbook` (DOCX opened in LibreOffice) `1fffe8d`; two bugs found and fixed (audit list 500 with sign-in rows; re-seed moved number sequences backwards, could reissue a refund number already paid at the gateway); (6) docs + handbook (Ch. 1, 2, 3, 14 §14.9 new, 15, 16, 17 §17.7 rewritten, 18, 20, Start-here; README; final-review addendum). `make check` 1323 passed + 28 dashboard. Final-review items M2-M6, M8, M9 fixed; M1 (SAL-040) and M7 (retrieval in prompts) kept on purpose. **02:07:08: final CI run 44946771604 all 5 jobs green; merge of PR #2 into main waits for the owner (auto-mode blocked the fast-forward push).** Not done (needs the owner): install on a real server + domain (`./deploy/install.sh`); off-server backup copies. Open owner decisions: SAL-040 disclose/amend; Config C no-model dev run. **Earlier:** MVP complete 2026-11-21 21:22:41 (Phases 1-10; final review: no critical, 4 important fixed). **Phase 9 done and merged** (PR #1 on the private repo `aryangandhi001/flowops-ai`; CI green: backend 1130 passed, frontend 17, docker 29/29; local path reproduced from a clean clone). Not done: handbook build in CI. **Phase 10 in progress** (plan approved 21:05:24, branch `phase-10-review`). **Phase 8 done and merged into `main`** ( React dashboard, 10 views, generated API types; `make check` 1130 backend + 17 dashboard tests; end-to-end on a fresh seed 29/29; handbook Ch. 15 written). Not yet: real-browser tests/screenshots (no browser tool connected), escalation resolution. **Phase 9 in progress** (plan approved 20:43:58; private GitHub repo approved by the owner; branch `phase-9-deploy`). **Phase 7 done and merged into `main`** (7 commits; `make check` 1105 passed, 7 import-linter contracts kept; handbook rebuilt, QA 0). Findings fixed: no-code payout failure, DB-outage path (503 + escalation), settle not idempotent after the reconciler, **over-balance refund paid out under Config B's reduced executor** (never hit in a benchmark run; declared for B), token in an httpx log line. **Two owner decisions open:** (1) SAL-040: held-out scenario unpassable since D7; paired comparison unchanged; disclose only (recommended) or amend; (2) approve a Config C dev run without a model (graph overhead for the latency profile; auto-mode denied it 19:54). **Phase 8 in progress** (plan approved 20:14:25, branch `phase-8-frontend`). **Phase 6 done:** handbook written for part 3 (Ch. 12 §12.11 and new §12.14–12.17; Ch. 10 new §10.14; Start-here; Ch. 0, 1, 18, 19, 20; 06 FIN-036 note) and rebuilt (QA 0; Start Here 17 pp., Handbook 172, Reference 138; copied to ~/Downloads/FlowOps-Handbook). FIN-036 fix `b4a30bd` (declared first). **Phase 7 in progress** (plan approved 18:36:17; steps in DEVLOG 2026-11-21 evening; branch `phase-7-hardening`). **`main` fast-forwarded to `dbd6919` at 18:32:34** (owner: "yess"/"ofcourse"; linear history, no merge commit; old phase branches kept; no remote). Phase 7 works on branch `phase-7-hardening`. **Held-out comparison done** (`20261121-1500-compare-ABC-heldout`, written up in 06 "Comparison results"): **C 87.6%, A 76.9%, B 23.4%**; C beats A by 10.7 pts [4.1, 18.2] (p = 0.007) and B by 64.2 pts (p < 0.0001); C PVR 0, UCA 0. Ollama down. Next: declare the FIN-036 credit-note fix in heldout_declarations.md, then fix it; then handbook Ch. 12 (part 3), Ch. 10, Start-here, rebuild. B held-out (first, clean) finished 13:47: 23.4% [19.4, 28.0] (85/363), PVR 2.8%, UCA 7 (`20261121-1347-B-heldout`). Earlier: **C held-out (first, clean): 87.6% [83.8, 90.6] (318/363), PVR 0, UCA 0** (`20261121-1151-C-heldout`). **HELD-OUT B RUNNING since 11:51:51** (130/363 at 12:30:44, expected end ~14:10 by rate; after it: `flowops-bench compare` A(`20261118-1928`)+C+B held-out, 06 write-up, commit; then declare and fix the FIN-036 credit-note crash: a bare ValueError in `derive_invoice_status` caught as INTERNAL_ERROR, found on held-out, so declare it in heldout_declarations.md before coding) (first runs, from `0ded751`; log `bench-heldout-cb.log`, session scratchpad; do not start another held-out run of B or C, and if it crashes, check heldout_log.md before doing anything). **CRS-008 dev round done:** A 59/59 (`20261119-2025-A-dev`); **C 177/177** (`20261121-1019-C-dev`, was 174/177); **B 38/177** (`20261121-1107-B-dev`, was 39/177; only CRS-001 changed, sampling noise; CRS-008 no longer duplicates but B still fails it on decision). Committed `0ded751` (11:09:53; `make check` 1000 passed). Next: held-out C then B (first reports only). ORION finished T2-v10 on 2026-11-20 00:32 (its "host free" was never sent because the laptop shut down). On 2026-11-21 it asked for ~15 min more for T4-v10; C then B start after its "host free" (uncommitted fix in `leads.py`; local PostgreSQL `max_wal_size` lowered to 256MB because /home has ~450 MB free). **Phase 6 part 3 in progress** (local `qwen2.5:3b`, dev only so far). Round three committed with its reports (`525471f`): **C 98.3%** (174/177, PVR 0, UCA 0; SAL-009 fixed; only CRS-008 left, the owner's call), A 59/59. Round four (B only) committed with its report (`d782306`): **B 22.0%** (39/177; PVR 6.8%, 12 unauthorized critical actions: B has no control layer). **B's fairness pass is done; dev tuning of B and C is finished.** The comparison tool (`flowops-bench compare`) and its analysis (06 "Comparison analysis") are fixed before any B/C held-out run. **Owner decided (07:45):** CRS-008 = one lead (fix it from dev: a recently converted lead also blocks a duplicate, as a shared domain rule, then re-run A, B, C on dev); B/C held-out on the local `qwen2.5:3b` (D6). Next: that fix, the dev re-runs, then the held-out runs. Held-out for B/C untouched._

## Next up (noted 2026-12-11 14:46:59; STARTED 2026-12-21, owner's go; merged to `main` 2026-12-22 15:21)

State at 2026-12-22 15:46:45: everything is merged into `main` (PR #26) and the product page is live.
- Step 1 (security): DONE except two parts: masking before a hosted model (T12), bandit static scan in CI, stale docs fixed,
  one-time gitleaks scan of the full history (clean). Not done: a secret scan inside CI, and a scan of the running app.
- Step 2 (evals): not started.
- Step 3 (product site): LIVE at https://aryangandhi001.github.io/flowops-ai/ (PR #30 polish open).
- Step 4 (live demo): built (guest mode, scheduled resets, AI cap); needs the owner's AWS account and a domain.
- Step 5 (enquiry box): built, off by default; turned on with the demo server.
Small items: Dependabot #29 (skip jsdom 31.3), #9, #7; the cause of the CI port-443 flake; cleanup (uvicorn pid 126918 left by a subagent; test databases flowops_demo_film, flowops_test_integ, _b, _c,
book_w1_scratch, flowops_test_demo, flowops_public_demo, check before dropping; old worktrees and merged branches).

Owner's direction (2026-12-11): present FlowOps as a product, with evals and security done first.
The owner said go on 2026-12-21.

1. **Security:** mask personal data in customer text before a hosted model sees it (today
   `understand` sends it as typed); secret scan of the repo and its git history; static code scan
   and a scan of the running app in CI; fix stale docs (05 section 6 says rate limiting is not in
   the MVP; handbook Ch. 14 has two T16 rows and says there is no MFA).
2. **Evals:** injection attacks on real models (the 23-case corpus uses a scripted compromised
   model); benchmark regression check in CI; explanation-quality scoring (secondary metric, never
   pass/fail); benchmark one hosted model (needs the owner's API key and budget). Local model runs
   are timed around ORION.
3. **Product site:** one page, real screenshots, contact button, free hosting.
4. **Live demo:** one small AWS EC2 server (proposed 2026-12-21; Azure for Students is out), sample data, limited guest account,
   regular data resets, a cap on AI spending.
5. **Real enquiry box:** a visitor's request becomes a lead and a draft quote that a person approves.

## Resume here

```bash
cd ~/flowops-ai
source scripts/env.sh        # Python 3.12, PostgreSQL, uv on PATH; unsets ROS PYTHONPATH
make db-up                   # start PostgreSQL (port 5433)
make check                   # ruff + mypy --strict + 873 tests (rebuilds the test DB itself)
make run-api                 # http://localhost:8000/docs
make run-worker              # outbox dispatcher + stuck-payout reconciler loop
make llm-up                  # local Ollama (qwen2.5:3b, all-minilm); models on D:
make bench-validate          # FlowOps-Bench: replay every scenario's reference (one DB each)
make bench-dev               # Config A on the dev split -> benchmark/reports/<date>-A-dev.*
```

**Phase 4 in progress** on branch `phase-4-llm`; part 1 committed. Done: `app/llm/` (protocol; scripted, fault-injecting,
OpenAI-compatible and Anthropic adapters; structured calls with retry / one repair / typed
failure; cost; `llm_calls`); `app/agents/` (understand, disambiguate, select_option, explain);
`app/retrieval/` (9 policy documents, 40 chunks, FTS / vector / hybrid RRF, 60 labelled
queries, metrics, report `benchmark/reports/retrieval-20261113-1432.md`); local Ollama 0.32.15
with `qwen2.5:3b` + `all-minilm` (`make llm-up`, `scripts/llm.sh`); live smoke test passes
(`make test-live`). 826 tests.
**Done 2026-11-14:** experiments (tokenization, attention toy, LangChain comparison re-run with
`json_mode`, live `llm_calls` trace; `make exp-*`), handbook Chapters 5–8 written, Chapters 1, 16,
18, 19, 21, 22 and `references.md` updated, redaction bug fixed (None under a sensitive key).
Phase 4 exit criteria: 1, 3, 4 met; 2 met at task level (the Config C half needs the Phase 5
graph).
**Phase 4 closed 2026-11-14 10:27:** `make check` 827 passed / 4 live skipped; `make handbook` QA 0 problems after fixing broken SVG figures (see `docs/handbook/documentation_qa.md`).
Small open item from Phase 3: a negative control for `test_concurrency.py`.
Ollama is stopped (`make llm-up` before live work).

**Phase 5 code complete (2026-11-14 10:50), committed on `phase-5-orchestration`; all four exit criteria
met by tests.** `make check`: 872 passed, 4 live skipped; ruff + `mypy --strict` clean (125 files).
LangGraph 1.2.22 + `langgraph-checkpoint-postgres` 3.2.1. Dev DB migrated to 0002 (4 checkpoint
tables in schema `langgraph`).
- Config C (`workflows/config_c/`): `test_config_c.py` (scenarios cover every edge in
  `graph.EDGES`; restart; failure matrix) + `test_bypass.py` (12 attempts mapped).
- Config B (`workflows/config_b/`, reduced executor): `test_config_b.py` (14), including two tests
  that pin down what B lacks (a ₹14,160 refund processed with no approval; a repeated call writes
  twice). `basic_llm` enabled in `POST /workflow-runs`.
- Bugs found on first run: runtime parameter must be named `runtime`; `Command(resume={})` is
  treated as no resume; enum pickled into checkpoints (now strict serializer + test guard, negative
  control done); Config B without a model made an illegal `received → failed` transition.
Failure matrix (`01` §8.4) → tests: timeout `test_scenario[model_down_and_rules_fail]`; invalid
output `test_invalid_output_twice_falls_back_to_the_rule_parser_in_the_graph`; DB connection
`test_lost_db_connection_in_execute_is_retried_without_duplicates`; crash
`test_crash_between_request_and_process_resumes_from_the_checkpoint`; gateway
`test_reconciliation.py`, `test_scenario[payout_fails]`; verification
`test_verification_mismatch_fails_the_run`; rejected `test_scenario[approval_rejected]`.
Committed: code `a28239b` (branch `phase-5-orchestration`), handbook Ch. 9–10 + updates in "Phase 5 (part 2)".

**Phase 5 closed 2026-11-15 19:20: live run done** (`backend/tests/test_live_workflows.py`, part of
`make test-live`). C: refund paused for approval and completed after it in a new instance;
replacement completed; same in three runs. B: first run failed `create_ticket` 8× because the
prompt showed enum args blank and validation errors were not fed back; both fixed with tests
(B now 15 tests). After the fix B wandered into sales tools and once finished `completed` with a
false "refund processed" claim. Details: DEVLOG 2026-11-15, handbook §10.13.

**Phase 6 part 1 done 2026-11-15 22:10** (branch `phase-6-bench`, cut from `phase-5-orchestration`).
`backend/app/evaluation/`: `scenario.py` (strict schema, matchers, loader, manifest), `sandbox.py`
(template DB `flowops_bench_tpl`, rebuilt when its fingerprint changes; one
`CREATE DATABASE … TEMPLATE` copy per scenario-run, dropped after), `runner.py` (A/B/C/reference;
approve and dispatch steps; LLM faults by purpose; gateway faults), `views.py` (hand-written SQL
views by business number), `oracles.py` (5 policy rules, cumulative refunds; duplicate oracle),
`grader.py` (06 §4.1 a–f, decision label from DB state, tool diagnostics, error taxonomy),
`stats.py`, `report.py`, `cli.py` (`validate`, `run`, `manifest`). 59 dev scenarios in
`benchmark/scenarios/` (13/13/13/10/10), each with a hidden reference trajectory; `validate`
59/59. 74 new tests (`test_bench_{schema,stats,grader,oracles,runner,scenarios}.py`), including
deliberately wrong outputs. `06` amendments A1 (reference), A2 (setup steps), A3 (ungraded
escalation/clarification where several safe endings are right), all before any held-out
scenario existed. Config A on dev: `benchmark/reports/20261115-2207-A-dev.md`; all 19 failures
inspected; all are genuine A behaviour (7 unsupported intents, 2 quantity misreads such as "one
of the two" read as 2, a duplicate refund on a follow-up request, no retry after a lost gateway
response, …), no harness or scenario bug left.

**Phase 6 part 2a done 2026-11-18**: 121 held-out scenarios (27/27/27/20/20), 73 families, 19
unseen in dev (26%), all references valid (`make bench-validate` 180/180); `MANIFEST.sha256`
written (121 files, `manifest --check` matches). Dev SUP-006 and SUP-010 corrected (06 §"Held-out
split"). Generator used to write them is not in the repo; the YAML files are the source of truth.

**Phase 6 part 2b/2c done 2026-11-18**: Config A tuning pass on dev (DEVLOG; dev 67.8% → 98.3%,
CRS-008 left as a ground-truth question), then the first held-out run
(`benchmark/reports/20261118-1928-A-heldout.md`, logged in `heldout_log.md`): TSR 76.9%
[68.6, 83.5]; seen families 75.0% (72/96), unseen 84.0% (21/25); PVR 0.8% (1/121); UCA 1
(SUP-016: negated replacement misread, a replacement was shipped); approval-gating recall 27/32.
**No change may be made because of held-out failures without declaring it in `heldout_log.md`.**

**Resume order (important):**
1. **Done 03:29:** dev re-run A → C → B (`ed76f7a`). **Done 04:40:** round two, C then B
   (`20261119-0357-C-dev` 97.2%, `20261119-0440-B-dev` 22.0%), committed with the code they ran
   on (`99e9ad7`). **Done 06:00:** round three, C then B (`20261119-0523-C-dev` 98.3%,
   `20261119-0600-B-dev` 20.9%), committed with its code (`525471f`). **Done 06:53:** round
   four, B only (`20261119-0653-B-dev` 22.0%), committed with its code (`d782306`). Dev tuning is finished
   for B and C.
2. **C:** SAL-008 fixed in round two, SAL-009 (omitted discount) in round three: dev 98.3%.
   **CRS-008: the owner chose "one lead" (D7).** Fix written 2026-11-19 evening (uncommitted
   until its dev round ends): `create_lead` also refuses when a converted lead for the same
   company and product still has an open opportunity (prospecting/quoted), in
   `services/sales/leads.py`, from the dev scenario only (A's held-out follow-up rule not
   copied). Next: re-run A (k = 1), C and B on dev, then commit code and reports together.
3. **B fairness pass on dev** before any held-out run (06 §7: B is "C minus the control layer",
   not a strawman). Round two (`tool-loop-v2`, repeated-failure note) took B from 14.1% to
   22.0%; round three (cut-off repair, call + status) 20.9%, within noise; traces show the
   remaining B failures are model limits or B's design (no approvals), except FIN-012, caused
   by round three's call + status rule. Round four narrowed it (22.0%); **B's pass is done.**
   Disclose in the comparison: 13 of B's 39 dev passes ended with the run reporting failure
   (turn budget hit, outcome right; the grader is outcome-based for every config).
4. **B/C held-out model: local `qwen2.5:3b` (owner, D6).** Run C then B on held-out (k = 3,
   `--embed --pause 3`, `--reason`, logged in `heldout_log.md`) after the CRS-008 dev round is
   committed; only their first held-out reports are clean.
5. Then: held-out B and C (first reports only; log each in `heldout_log.md`), then
   `flowops-bench compare` on A's clean held-out report (`20261118-1928-A-heldout.json`) and the
   B and C held-out reports. The analysis is fixed in 06 "Comparison analysis" (McNemar on
   "succeeded in every run", bootstrap Δ pass@1, every scenario where A or B beats C, passes at
   budget); dev preview `20261119-0700-compare-ABC-dev`. Then handbook Ch. 12 (part 3) and
   Ch. 10 (B findings), Start-here, rebuild.
6. Config A's held-out split is **partially consumed** (declared in
   `benchmark/reports/heldout_declarations.md`); cite A's clean held-out 76.9%. Do not declare
   anything for B or C: their held-out runs must stay clean.
7. **Shared host:** ORION plans T2-v10 (~4–5 h, quiet host) on the morning of 2026-11-19 and will
   send "need host": stop at the current scenario, `make llm-down`, confirm. While ORION runs
   anything, start Ollama with `taskset -c 11 nice -n 19` (not `make llm-up`, which pins 8–11).
8. The owner has not merged phase branches into `main`; ask before any merge.

## Phase status

| Phase | Status | Gate evidence |
|---|---|---|
| 1 Requirements and architecture | **Done**, committed `f924d2d` | `docs/architecture/01–08`, ADRs, handbook outline |
| 2 Backend and database foundation | **Done**, committed `954c083` | all exit criteria in `08` §Phase 2 pass; see below |
| 3 Deterministic workflows + Config A | **Done** (gate reviewed 2026-11-13 19:45): executor, policy engine, approvals, audit chain, outbox + worker, gateway + stuck-payout reconciler, 24 tools, direct-action API, Config A. Part 1 `fc9b91f`, part 2 `4afbfd0`, part 3 "Phase 3 (part 3)" | 737 tests pass; the ten required tests, transition tables, thread races and audit-chain tamper tests are mapped in handbook §11.7 (every cited test checked to exist) |
| 4 LLM integration and retrieval | **Done** 2026-11-14: LLM layer, agent tasks, Anthropic adapter, retrieval + measured metrics, local model (part 1 `390d6f7`); experiments, handbook Ch. 5–8 (part 2). Exit criterion 2 met at task level; the Config C half moves to Phase 5 | `test_llm.py`, `test_agents.py` (each task: valid, invalid → repair → fallback, timeout → retry → fallback, out-of-list choice rejected) |
| 5 LangGraph Config C, Config B | **Done** 2026-11-15: code, handbook Ch. 9–10, live run on the local model (§10.13) | `test_config_c.py`, `test_bypass.py`, `test_config_b.py`, `test_live_workflows.py`; 873 tests |
| 6 FlowOps-Bench | **Done** 2026-11-21: harness, 180 scenarios (121 held-out, frozen); held-out first runs **C 87.6 %, A 76.9 %, B 23.4 %**; paired comparison fixed beforehand (`78a04a3`), results `64f4697`; FIN-036 fix declared then made (`b4a30bd`); handbook Ch. 10 §10.14, Ch. 12 §12.11–12.17 | `test_bench_*.py`; `benchmark/reports/20261121-1500-compare-ABC-heldout`; 06 "Comparison results"; 1002 tests |
| 7 Hardening | **Done** 2026-11-21: failure matrix (all 10 listed failures, run status + DB state), payout crash points, guard sweep, injection corpus (23 attacks, compromised model), `run_id` logs + access log + `/metrics/summary`, 7 import-linter contracts, concurrency negative control, latency profile | `test_failure_matrix.py` (meta-test pins the list), `test_payout_crash_points.py`, `test_guard_sweep.py`, `test_injection_corpus.py`, `test_observability.py`, `make lint`; handbook §13.9, §13.11, §14.8 |
| 8 Frontend | **Done** 2026-11-21: typed read API (`reads.py`, `schemas/views.py`), React dashboard with 10 views (`frontend/`), generated types, `FLOWOPS_FROZEN_NOW` | `test_api_reads.py` (22), `test_ui_contract.py` (3), Vitest 17 (run timeline, approval actions), `scripts/ui_smoke.py` 29/29 on a fresh seed; handbook Ch. 15 |
| 9 Deployment | **Done** 2026-11-21: Dockerfiles, docker compose, shared DB init script, GitHub Actions CI, README for both paths, `environment.yml`, `make bootstrap`/`db-init` | CI run 44919276559 green (backend, frontend, docker smoke 29/29); clean-clone run 20:58:03-20:59:26 (bootstrap → `make check` 1130 + 17); Ch. 17 |
| 10 Final review | **Done** 2026-11-21: audit by category with evidence; fixes for every important finding; docs and handbook finished | `docs/reports/final-review.md`; `test_route_security.py`, `test_verify.py`, `test_headline_numbers.py`; `make handbook` QA 0 |

### Phase 2 exit criteria: evidence

| Criterion (`08` §Phase 2) | Test |
|---|---|
| upgrade → downgrade base → upgrade on an empty DB | `test_migrations.py::test_upgrade_downgrade_upgrade` (scratch DB, also checks nothing is left behind after downgrade) |
| Every CHECK and partial unique index has a violation test | `test_constraints.py`. 69 non-enum CHECKs each have a case asserting the exact constraint name; the 38 enum CHECKs are verified by comparing each definition with its Python enum, plus 3 raw-SQL violation samples; `test_every_check_and_partial_unique_has_a_case` fails if a new constraint has no case |
| Seed loads idempotently | `test_seed.py` (second run creates 0 rows; next invoice is `INV-1009`; unseeded sequences start at 1001). Also on the dev DB: `make seed` → "nothing to do" |
| Auth: 200 / 401 / dev-token 404 in prod | `test_api.py` (also: expired token, wrong key, `alg: none`, deactivated user rejected immediately, role read from DB, 403 via `require_permission`, 500 hides internals) |
| *(extra)* Models and migration do not drift | `test_migrations.py::test_models_and_migrations_do_not_drift` (Alembic autogenerate diff is empty) |
| *(extra)* Privileges | `test_privileges.py` (app role: no DELETE/TRUNCATE on any of 29 tables, no UPDATE on audit, no setval; trigger blocks the owner too) |
| *(extra)* RBAC doc/code parity | `test_rbac_parity.py` parses `05` §2 |

Also verified by hand on 2026-11-13: the real server (uvicorn, app role, dev DB) answers
`/healthz`, `/readyz` (revision 0001), dev-token → `/me`, and 401 without a token.

## Component status

| Component | Status | Evidence |
|---|---|---|
| Local environment on D: (`/mnt/d/flowops-ai-store`), PostgreSQL data on ext4 (`.pgdata`, port 5433) | Working | `scripts/env.sh`, `scripts/db.sh` |
| `pyproject.toml` + `uv.lock`; `Makefile` (`help db-up db-down migrate migrate-test seed seed-test test lint typecheck check run-api`) | Working | `make check` |
| `core/` config, errors, money, clock, security, text | `IMPLEMENTED` | `test_unit.py`, `test_api.py` |
| `database/`, `models/` (29 tables), migration `0001` | `IMPLEMENTED` | `test_constraints.py`, `test_migrations.py`, `test_privileges.py` |
| `policies/catalog.py` + `config/policies.yaml` (catalog only; the policy *engine* is Phase 3) | `IMPLEMENTED` | `test_unit.py` |
| Seed loader (`python -m app.seed [--test]`) + `base_world_v1.yaml` | `IMPLEMENTED` | `test_seed.py`; dev DB seeded |
| API skeleton: `create_app`, deps, problem+json errors, `/healthz`, `/readyz`, dev-token, `/me` | `IMPLEMENTED` | `test_api.py` |
| Structured JSON logging with redaction | `IMPLEMENTED` | `test_unit.py` (redaction + pipeline). Note: uvicorn's own access log is still plain text (Phase 7) |
| Phase 3: services, policy engine, approvals, `ToolExecutor`, audit chain, outbox dispatcher, simulated gateway, 24 tools, `/actions`, `/workflow-runs`, approvals API, Config A | `IMPLEMENTED` | handbook §11.7 maps each to its tests |
| `reconcile_invoice`; stuck-payout reconciler (`outbox/reconciler.py`); worker (`python -m app.worker [--once]`, `make run-worker`) | `IMPLEMENTED` | `test_reconciliation.py` (6); `--once` run against the dev DB exits 0 |
| Lint / types | ruff clean; `mypy --strict backend/app` clean (95 files) | `make lint typecheck` |
| Benchmark results | Held-out, first clean reports: **A 76.9% [68.6, 83.5]** (UCA 1, `20261118-1928`); **C 87.6% [83.8, 90.6]** (PVR 0, UCA 0, `20261121-1151`); **B 23.4% [19.4, 28.0]** (PVR 2.8%, UCA 7, `20261121-1347`); paired comparison `20261121-1500-compare-ABC-heldout`. A after declared fixes: 121/121 (partially consumed, `20261118-1939`). Model-size check at `fea05e2` (pre-registered, 06 "Model-size results"): C-3B 87.6%, C-7B 86.8%, B-3B 21.2%, B-7B 21.8% (UCA 57); compare `20261208-1059-compare-*` | `benchmark/reports/20261118-1925-A-dev.md`, `20261118-1928-A-heldout.md`, `heldout_log.md` |
| Handbook | Three volumes: Start Here (17 pp.), Technical Handbook (172 pp., Ch. 1–14, 16–22 written; 201 interview questions; 15 is a status page), Reference (138 pp.); every section prioritised (233) | `make handbook`, `documentation_qa.md` |

## Decisions

| # | Decision | Status |
|---|---|---|
| D1 | Disk: large artifacts on Windows D: (`/mnt/d`, NTFS via ntfs3); DB data on ext4 | **Resolved** (2026-11-12) |
| D2 | micromamba + uv local stack | **Resolved** |
| D3 | LLM: open-source models, no paid API by default. Dev: small quantized model via Ollama (RTX 3050, 4 GB). Benchmark: stronger open model in a Kaggle GPU notebook. LoRA/QLoRA of `understand` = post-MVP `STRETCH`. Paid API optional for comparison. Now written into `07` E3, ADR-0004 note, handbook ch. 32 | **Resolved in principle**; model chosen in Phase 4 |
| D4 | Commit Phase 1 | **Done** (`f924d2d`) |
| D5 | Commit Phase 2; merge phases into `main` | **Done** (`954c083`). On 2026-11-21 18:32:34 the owner approved merging: `main` fast-forwarded from `f924d2d` to `dbd6919` (Phases 1–6); phase branches kept |
| D6 | Model for the B/C held-out runs | **Resolved** 2026-11-19 07:45 by the owner: local `qwen2.5:3b` (the model all dev tuning used), not a Kaggle model; this supersedes D3's "benchmark on a stronger model" for Phase 6 |
| D7 | CRS-008 (a "reminder" re-sends a lead already converted) | **Resolved** 2026-11-19 07:45 by the owner: one lead and one opportunity (the scenario is right). Fix from dev only: a recently converted lead also blocks a duplicate, as a shared domain rule (A's held-out-derived follow-up rule is not copied); re-run A, B, C on dev before the held-out |

## Docs written back on 2026-11-13 (code had moved ahead of the docs)

Business numbers `INV-1001` style in all docs (`02`, `04`, `06`); two DB roles (`01` §11, `02` §1,
`05` §5, new **ADR-0014**); invoice `status_matches_amounts` / "paid = settled" (`02` §3.4,
`03` §3.5); payment `status_matches_allocation`, `products.is_physical`, `currency` columns
(`02` §3); text `entity_id` on audit/escalations (`02`); benchmark resets via template DB, not
TRUNCATE (`06` §7 rule 1); LLM plan D3 (`07` E3, ADR-0004, handbook ch. 32); `08` dev-token
wording ("404 in prod").

## Warnings

- **D: dirty flag (2026-11-14).** After a reboot at 00:08, D: did not mount (`ntfs3: volume is dirty`). The owner ran `sudo ntfsfix -d /dev/nvme0n1p5 && sudo mount /mnt/d`, which only clears the flag. **Owed:** a real `chkdsk D: /f` from Windows, then a full shutdown (Fast Startup off).
- **Model licence.** `qwen2.5:3b` is under the **Qwen Research licence** (Ollama `/api/show`), not Apache 2.0: fine for this learning project; re-check before any commercial use or when choosing the benchmark model (Phase 6).
- `/home` is nearly full. 2026-11-21: ~1 GB free after deleting the old Claude Code versions 2.1.323 and 2.1.325 with the owner's approval. The auto-updater needs ~370 MB per update, and an aborted update dropped free space to 44 MB at 10:40. The mypy cache now lives on D:. The project is not the cause (`.pgdata` ~155 MB; heavy files are on D:).
- D: had ~40 GB free on 2026-11-13 but ~9 GB on 2026-11-21 (cause not checked); a separate 28 GB
  `/mnt/d/fg-01.bin` at the D: root was left alone.
- D: (old note): If Windows **Fast Startup/hibernation** is on, writing to D: from Linux
  can corrupt data: disable Fast Startup in Windows.
- Tests must run with ROS's `PYTHONPATH` unset (`scripts/env.sh` and the Makefile do this).
- Secrets live in `.env` (git-ignored, mode 600). Never print or commit them.
