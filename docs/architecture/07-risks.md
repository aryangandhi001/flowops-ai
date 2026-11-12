# 07 — Technical Risks and Design Decisions

**Status:** living document; reviewed at the end of every phase. L = likelihood, I = impact
(H/M/L).

## 1. Environment risks (this machine, 2026-11-12)

| # | Risk | L | I | Mitigation | Owner decision needed? |
|---|---|:-:|:-:|---|---|
| E1 | `/home` has **1.9 GB free** (96% used). Python 3.12 + deps (~400 MB), PostgreSQL (~150 MB), frontend `node_modules` (~250 MB) and package caches could fill the disk and destabilise the whole machine | H | H | Install with caches disabled or cleaned immediately; no PyTorch (ONNX embeddings, ~100 MB model); measure `df` after each install; stop if free space drops below 500 MB | **Yes:** free space, or approve the budget |
| E2 | No Docker, no root, system Python 3.10 | Certain | M | micromamba (single static binary, conda-forge) provides Python 3.12, PostgreSQL 16 and pgvector in user space (ADR-0012). `docker-compose.yml` and the Dockerfile are still written, and exercised in GitHub Actions; they are labelled *untested locally* | No |
| E3 | No paid LLM API; local GPU is an RTX 3050 with 4 GB VRAM | Certain | H for B/C results | Everything is built and tested against a scripted LLM adapter. Development uses a small quantized open model (3–4B class) via Ollama through the OpenAI-compatible adapter. B/C benchmark numbers come from a stronger open model run as a batch inside a Kaggle GPU notebook (PostgreSQL, model server and harness all in the notebook). A paid API stays optional, for comparison only. Residual risk: open models at this size may score low on B/C; that is a reportable result, not a reason to change the benchmark | No: resolved in principle (D3, 2026-11-12); exact model chosen in Phase 4 |
| E4 | ROS Humble on `PYTHONPATH` breaks pytest collection | Certain | L | Run tests with `env -u PYTHONPATH`; Makefile targets do this automatically | No |

## 2. Engineering risks

| # | Risk | L | I | Mitigation |
|---|---|:-:|:-:|---|
| R1 | **Scope explosion.** The specification is very large (app, benchmark, frontend, 30+ chapter handbook, curriculum) | H | H | Strict phase gates with exit criteria (`08-implementation-plan.md`); explicit MVP cut list; nothing marked `STRETCH` is claimed |
| R2 | **Benchmark designed by the system's author favours it** | H | H | Pre-registered metrics (`06-benchmark-design.md`); B given ordinary security; A engineered seriously; family-level held-out split; per-scenario results published, including losses |
| R3 | **Held-out leakage** through prompt iteration | M | H | Frozen manifest hash; held-out run log; declared amendments; few-shots from dev only |
| R4 | **Template-generated scenarios lack diversity**, so success rates are inflated | H | M | Hand-written seeds per family; paraphrase variants; report unseen-family results separately; state the limitation |
| R5 | **LLM nondeterminism.** Current Claude models reject `temperature`/`top_p`, so greedy decoding cannot be forced | Certain | M | Repeated runs (pass@1, pass^k); the design does not depend on determinism, since every LLM output is validated |
| R6 | **Money logic concurrency bugs** (double allocation, refund races) | M | H | Row locks, conditional UPDATEs, CHECK constraints as a backstop, explicit multi-threaded concurrency tests against real PostgreSQL |
| R7 | **Dual-write with the external gateway** (paid but not recorded) | M | H | `processing` state, idempotency key forwarded to gateway, stuck-payout reconciler, fault-injection tests at each crash point |
| R8 | **LangGraph API or checkpoint-schema churn** | M | M | Pin exact versions; keep LangGraph inside `workflows/graph.py`; domain logic framework-free; the DB, not the checkpoint, is the source of truth |
| R9 | **Hash-chained audit serialises writes** | L (MVP) | M | Accept for MVP; measure audit insert time in load test; documented upgrade path (per-partition chains) |
| R10 | **Policy prose drifts from structured policy** | M | M | Consistency test extracts numbers from prose and compares with active policies |
| R11 | **Embedding model download and footprint** on a full disk | M | M | Small ONNX model (384-dim, ~100 MB) or provider embeddings; full-text retrieval as a no-embedding fallback; RAG is not on the critical path for correctness |
| R12 | **Mermaid/PDF/DOCX toolchain** (no pandoc; the Playwright browser cache is gone) | M | M | Decide the docs toolchain in Phase 9: pandoc via micromamba (DOCX) + Playwright/Chromium (PDF) or LibreOffice (present) as fallback; validate diagrams by rendering them |
| R13 | **Learner comprehension.** A large codebase the owner cannot explain defeats the purpose | M | H | Per-phase walkthrough notes in `docs/DEVLOG.md`; small modules; "explain-it" checkpoints at each phase gate; no unexplained generated code |
| R14 | **Dev JWT auth mistaken for real auth** | M | M | 404 outside `dev`; labelled everywhere as development-only |
| R15 | **Cost overrun** from repeated benchmark runs | M | M | Budget agreed up front; cost estimated with `count_tokens` on dev before any held-out run; `--max-cost` guard in the runner aborts when the estimate is exceeded |

## 3. Key design decisions (index)

Each decision has an ADR in `docs/decisions/` with context, options, consequences and
conditions for revisiting.

| ADR | Decision |
|---|---|
| 0001 | Modular monolith: one codebase, one image, two process roles |
| 0002 | PostgreSQL as the only datastore (business data, outbox, vectors, traces) |
| 0003 | LangGraph for the Config C graph; database remains the source of truth |
| 0004 | Own provider-independent LLM client; LangChain only in learning experiments |
| 0005 | Bounded action space: the LLM chooses among deterministically computed options |
| 0006 | Single write path: every business write goes through the ToolExecutor |
| 0007 | Three-level idempotency and an external-gateway simulation with its own transaction |
| 0008 | Synchronous run execution; transactional outbox for cross-workflow hand-offs |
| 0009 | Approvals are payload-bound, single-use, four-eyes, enforced in code and DB |
| 0010 | Structured policies are authoritative; RAG over prose only grounds and explains |
| 0011 | Money as NUMERIC/Decimal, single currency, immutable financial records |
| 0012 | Local environment without Docker or root: micromamba + uv |
| 0013 | Outcome-based deterministic evaluation; trajectory metrics as diagnostics |
