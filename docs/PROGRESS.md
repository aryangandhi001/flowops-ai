# FlowOps AI — Progress Tracker

**Read this first when resuming work.** Updated at the end of every working session.
Status labels: `DESIGNED`, `PARTIAL`, `IMPLEMENTED` (code + passing tests), `PLANNED`, `STRETCH`.

_Last updated: 2026-11-13 20:35. Phase 4 part 1 committed on `phase-4-llm` (826 tests)._ _Earlier: Phase 3 **complete** on `phase-3-workflows`: all exit criteria pass, 737 tests. Config A committed (`4afbfd0`); remainder committed in "Phase 3 (part 3)"._

## Resume here

```bash
cd ~/flowops-ai
source scripts/env.sh        # Python 3.12, PostgreSQL, uv on PATH; unsets ROS PYTHONPATH
make db-up                   # start PostgreSQL (port 5433)
make check                   # ruff + mypy --strict + 737 tests (rebuilds the test DB itself)
make run-api                 # http://localhost:8000/docs
make run-worker              # outbox dispatcher + stuck-payout reconciler loop
make llm-up                  # local Ollama (qwen2.5:3b, all-minilm); models on D:
```

**Phase 4 in progress** on branch `phase-4-llm`; part 1 committed. Done: `app/llm/` (protocol; scripted, fault-injecting,
OpenAI-compatible and Anthropic adapters; structured calls with retry / one repair / typed
failure; cost; `llm_calls`); `app/agents/` (understand, disambiguate, select_option, explain);
`app/retrieval/` (9 policy documents, 40 chunks, FTS / vector / hybrid RRF, 60 labelled
queries, metrics, report `benchmark/reports/retrieval-20261113-1432.md`); local Ollama 0.32.15
with `qwen2.5:3b` + `all-minilm` (`make llm-up`, `scripts/llm.sh`); live smoke test passes
(`make test-live`). 826 tests.
**Next:** `experiments/` (tokenization, LangChain primitives); handbook Chapters 5–8 with the
measured results; then the Phase 4 gate. The `LLM_PROVIDER=none` → Config C criterion is checked
at task level now; the Config C half needs the Phase 5 graph.
Small open item from Phase 3: a negative control for `test_concurrency.py`.

## Phase status

| Phase | Status | Gate evidence |
|---|---|---|
| 1 Requirements and architecture | **Done**, committed `f924d2d` | `docs/architecture/01–08`, ADRs, handbook outline |
| 2 Backend and database foundation | **Done**, committed `954c083` | all exit criteria in `08` §Phase 2 pass; see below |
| 3 Deterministic workflows + Config A | **Done** (gate reviewed 2026-11-13 19:45): executor, policy engine, approvals, audit chain, outbox + worker, gateway + stuck-payout reconciler, 24 tools, direct-action API, Config A. Part 1 `fc9b91f`, part 2 `4afbfd0`, part 3 "Phase 3 (part 3)" | 737 tests pass; the ten required tests, transition tables, thread races and audit-chain tamper tests are mapped in handbook §11.7 (every cited test checked to exist) |
| 4 LLM integration and retrieval | **In progress**: LLM layer, agent tasks, Anthropic adapter, retrieval + measured metrics, local model done (part 1 committed on `phase-4-llm`); experiments, handbook ch. 5–8 remaining | `test_llm.py`, `test_agents.py` (each task: valid, invalid → repair → fallback, timeout → retry → fallback, out-of-list choice rejected) |
| 5–10 | Not started | — |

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
| Benchmark results | **None. Nothing has been run.** | — |
| Handbook | Phases 1–3 chapters written (1–4, 11, 13, 14 extended for Phase 3; 123 interview questions); 5–10, 15 are status pages | `make handbook` |

## Decisions

| # | Decision | Status |
|---|---|---|
| D1 | Disk: large artifacts on Windows D: (`/mnt/d`, NTFS via ntfs3); DB data on ext4 | **Resolved** (2026-11-12) |
| D2 | micromamba + uv local stack | **Resolved** |
| D3 | LLM: open-source models, no paid API by default. Dev: small quantized model via Ollama (RTX 3050, 4 GB). Benchmark: stronger open model in a Kaggle GPU notebook. LoRA/QLoRA of `understand` = post-MVP `STRETCH`. Paid API optional for comparison. Now written into `07` E3, ADR-0004 note, handbook ch. 32 | **Resolved in principle**; model chosen in Phase 4 |
| D4 | Commit Phase 1 | **Done** (`f924d2d`) |
| D5 | Commit Phase 2 | **Done** (`954c083` on branch `phase-2-backend-foundation`; `main` is still at `f924d2d` until the owner merges) |

## Docs written back on 2026-11-13 (code had moved ahead of the docs)

Business numbers `INV-1001` style in all docs (`02`, `04`, `06`); two DB roles (`01` §11, `02` §1,
`05` §5, new **ADR-0014**); invoice `status_matches_amounts` / "paid = settled" (`02` §3.4,
`03` §3.5); payment `status_matches_allocation`, `products.is_physical`, `currency` columns
(`02` §3); text `entity_id` on audit/escalations (`02`); benchmark resets via template DB, not
TRUNCATE (`06` §7 rule 1); LLM plan D3 (`07` E3, ADR-0004, handbook ch. 32); `08` dev-token
wording ("404 in prod").

## Warnings

- `/home` has **~0.9 GB free** (was 1.3 GB at session start). The project is not the cause
  (`.pgdata` is 80 MB): a Claude Code auto-update added 346 MB. Old Claude Code versions in
  `~/.local/share/claude/versions/` (2.1.312, .316, .322) hold ~920 MB and could be removed by
  the owner.
- D: has ~40 GB free after the owner deleted a game repack (2026-11-13); a separate 28 GB
  `/mnt/d/fg-01.bin` at the D: root was left alone.
- D: (old note): If Windows **Fast Startup/hibernation** is on, writing to D: from Linux
  can corrupt data: disable Fast Startup in Windows.
- Tests must run with ROS's `PYTHONPATH` unset (`scripts/env.sh` and the Makefile do this).
- Secrets live in `.env` (git-ignored, mode 600). Never print or commit them.
