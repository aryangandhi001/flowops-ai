# FlowOps AI — Progress Tracker

**Read this first when resuming work.** It is updated at the end of every working session.
Status labels: `DESIGNED`, `PARTIAL`, `IMPLEMENTED` (code + passing tests), `PLANNED`, `STRETCH`.

_Last updated: 2026-11-12 (end of Phase 1)._

## Phase status

| Phase | Status | Gate evidence |
|---|---|---|
| 1 Requirements and architecture | **Done** (awaiting owner review) | `docs/architecture/01–08`, `docs/decisions/` (13 ADRs), `docs/handbook/OUTLINE.md` |
| 2 Backend and database foundation | Not started; **blocked on decisions D1–D2 below** | — |
| 3 Deterministic workflows + Config A | Not started | — |
| 4 LLM integration + retrieval | Not started; live LLM work blocked on D3 | — |
| 5 Orchestration (Configs B, C) | Not started | — |
| 6 FlowOps-Bench | Not started | — |
| 7 Reliability/security hardening | Not started | — |
| 8 Frontend | Not started | — |
| 9 Deployment and CI | Not started | — |
| 10 Final review + handbook | Not started | — |

## Component status

| Component | Status |
|---|---|
| Architecture, data model, state machines, API contracts, security boundaries | `DESIGNED` |
| Benchmark design (metrics pre-registered) | `DESIGNED` |
| Code (backend, frontend, benchmark) | none yet |
| Benchmark results | **none; nothing has been run** |
| Handbook | outline only |

## Open decisions for the owner

| # | Decision | Blocks | Recommendation |
|---|---|---|---|
| D1 | Disk space: `/home` has 1.9 GB free. Full stack needs ~1 GB (Python env ~400 MB, PostgreSQL ~150 MB, node_modules ~250 MB, embedding model ~100 MB) | Phase 2 installs | Free ≥ 3 GB before Phase 2, or approve installing within the current budget with caches cleaned and a hard stop at 500 MB free |
| D2 | Confirm local stack: micromamba (Python 3.12 + PostgreSQL 16 + pgvector, user space) + uv | Phase 2 | Approve (ADR-0012) |
| D3 | LLM provider, model and benchmark budget | Phase 4 live tests; Phase 6 B/C results | See phase summary in DEVLOG |
| D4 | Commit Phase 1 to git? (repo initialised, nothing committed) | — | Yes, after your review |

## Resume commands

None yet (no code). From Phase 2 on, this section will list `make` targets. Tests must run
with `env -u PYTHONPATH` because the shell sources ROS Humble.
