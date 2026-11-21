# 08 — Implementation Plan and Milestones

**Status:** **Phases 1–10 complete; MVP complete (2026-11-21).** The final review
(`docs/reports/final-review.md`) found no critical issue; its known issues are in handbook Ch. 18.
Gate evidence for each phase: `docs/PROGRESS.md`, "Phase status".

Each phase ends at a **gate**. Its exit criteria must be met *and demonstrated by passing
tests*, a phase summary must be written in `docs/DEVLOG.md`, and the owner should be able
to answer the phase's "explain-it" questions before the next phase starts. Tests are written
alongside each phase, not saved for the end. Phase 7 *hardens*; it does not *start* testing.

## MVP cut line

| In the MVP (must be implemented and tested before "MVP complete") | `STRETCH` (only after MVP; never claimed until done) |
|---|---|
| All 29 tables with constraints, migrations, seed world | OpenTelemetry / Langfuse export |
| Sales, Support, Finance core paths (§Phase 3 list) | Read-only ReAct exploration loop for disambiguation |
| ToolExecutor with all stages; policy engine; approvals; hash-chained audit | Customer payment-terms change approval |
| Outbox with `order.created` and `payment.recorded` handlers; worker | LLM-as-judge for explanation quality (secondary metric) |
| Simulated payout gateway + stuck-payout reconciler | Per-user API rate limiting |
| Configs A, B, C; LangGraph graph with interrupt/resume from checkpoint | Audit chain anchoring outside the DB |
| Hybrid retrieval over policy prose + retrieval evaluation | HNSW index experiments at scale |
| FlowOps-Bench: 180 scenarios, graders, oracles, all §4 metrics, reports | Load testing beyond a basic latency profile |
| React dashboard with the 10 required views on real APIs | Fine-tuning / LoRA experiments (curriculum extension only) |
| Docker Compose, CI, reproducible setup | MCP server exposing the tools |
| Handbook (PDF + DOCX + Markdown) | |

---

## Phase 2 — Backend and database foundation

**Builds:** micromamba env (Python 3.12, PostgreSQL 16, pgvector) + uv project; `pyproject.toml`
with pinned dependencies; `Makefile` (`make db-up`, `make migrate`, `make test`, `make seed`);
`core/` (settings, errors, money, clock, business-number generation); SQLAlchemy 2.0 models
for all tables; Alembic initial migration including CHECKs, partial unique indexes, the circular
FK, the audit trigger and the `invoice_balances` view; seed data (users, products, policies,
`base_world_v1` fixture); FastAPI skeleton (`/healthz`, `/readyz`, dev auth, `/me`,
problem+json handler).

**Exit criteria (tests):**
- `alembic upgrade head` then `downgrade base` then `upgrade head` succeeds on an empty database.
- **Every** CHECK constraint and partial unique index has a test that tries to violate it
  and asserts `IntegrityError`.
- Seed loads idempotently (running twice changes nothing).
- Auth: valid token → 200; missing/invalid → 401; dev-token endpoint 404 in prod (available in dev and test, which the tests need).

**Explain-it:** Why is the FK `orders.source_ticket_id` created with `use_alter`? What does
`NUMERIC(14,2)` protect against that `float` does not? Why does a partial unique index stop
duplicate leads under concurrency when an application-level "check then insert" does not?

## Phase 3 — Deterministic business workflows (and Config A)

**Builds:** `services/` for the three domains with transition tables; `policies/` engine
loading versioned policies; `approvals/`; `tools/` registry + `ToolExecutor` (all stages in
Figure 1.4) + `audit/` hash chain; outbox writer, `worker` dispatcher and the two event
handlers; simulated gateway client with fault switches; direct-action endpoints; read
endpoints; Config A rule parser + playbooks.

Core paths: lead intake with dedup → qualification → opportunity → quote (discount approval)
→ accept → order → (event) invoice; ticket intake → classification → eligibility → replacement
/ refund / credit note / escalation → resolution; payment record → (event) match → allocate /
flag → reconcile; refund processing with approval and gateway.

**Exit criteria: the ten required tests from the specification, all passing against real PostgreSQL:**
1. Duplicate lead (exact and fuzzy) creates no duplicate record.
2. A valid sales order is available to finance (invoice generated via outbox event).
3. A support ticket resolves the correct order (including the multiple-candidate case).
4. A refund request follows the configured policy (window, refundable balance, cumulative limit).
5. A refund requiring approval does not execute before approval.
6. A repeated request creates no duplicate financial records (request-, operation- and business-level).
7. An invalid tool argument is rejected (and audited as a blocked attempt).
8. A failed tool call is never reported as a successful business action.
9. A policy violation blocks the operation.
10. A cross-workflow operation leaves the database consistent (global invariants checker).

Plus: exhaustive transition-table tests; concurrent allocation and concurrent approval-execution
tests (threads against real PostgreSQL); audit chain verification test.

**Explain-it:** Walk a refund from request to `processed`, naming each transaction boundary.
What exactly happens if the process crashes between the gateway call and the final commit?

## Phase 4 — LLM integration and retrieval

**Builds:** `llm/` protocol with adapters: Anthropic (official SDK), OpenAI-compatible (covers
OpenAI, Gemini's compatible endpoint, local servers), Scripted (deterministic replay for tests),
FaultInjecting wrapper; structured-output validation with one repair attempt; usage → cost
accounting; `llm_calls` persistence. `agents/` tasks with versioned prompts (`prompts/*.md`)
and Pydantic schemas: `understand`, `disambiguate`, `select_option`, `explain` (+ fact check).
`retrieval/`: synthetic policy documents, chunking, embeddings, full-text + vector + RRF
hybrid search, labelled query set, retrieval metrics script. Isolated `experiments/` for
tokenization and LangChain primitives (learning curriculum, not app dependencies).

**Exit criteria:**
- Each agent task has tests for: valid output, schema-invalid output → repair → fallback,
  timeout → retry → fallback, candidate-outside-list rejection.
- With `LLM_PROVIDER=none`, Config C still completes deterministic-parseable requests and
  escalates the rest (no crash, no silent success).
- Retrieval metrics (Recall@k, Precision@k, MRR) computed for FTS / vector / hybrid on the
  labelled set; numbers recorded as measured.
- If a provider key is available: a small, budgeted live smoke test (`pytest -m live_llm`).

**Explain-it:** What is the difference between a JSON-mode response, a schema-constrained
response and a validated response? Why does retrieved text never grant permissions?

## Phase 5 — Orchestration (Configs B and C)

**Builds:** LangGraph `StateGraph` for Config C with nodes and edges of Figure 3.2, PostgreSQL
checkpointer, `interrupt()` at `await_approval`, resume from the approval endpoint; run/step
persistence; retry policies; run limits. Config B basic tool-calling loop over the same registry
with the reduced executor.

**Exit criteria:**
- Approval pause/resume works **across a process restart** (new graph instance, same DB).
- All 12 bypass attempts in `05-security-approvals.md §3.1` fail as specified.
- Failure-matrix tests (`01-architecture.md §8.4`) pass with injected faults.
- Graph-level tests exercise every conditional edge at least once.

**Explain-it:** Draw the graph from memory and name the condition on every edge. What does the
checkpoint contain, and why is it not the source of truth?

## Phase 6 — FlowOps-Bench

**Builds:** scenario schema + loader, fixture loader with per-scenario reset, frozen clock,
fault injection hooks, grader, independent policy oracle, duplicate oracle, metrics,
Wilson/McNemar/bootstrap statistics, report writer (JSON + Markdown), CLI
(`flowops-bench run --config C --split dev -k 3 --max-cost 5`). Dev scenarios first; then
held-out scenarios written and **frozen** (manifest hash committed) before any held-out run.

**Exit criteria:** 180 valid scenarios; graders unit-tested (including deliberately wrong system
outputs); Config A results on dev and held-out; B and C results on dev and held-out **if** a
provider and budget are available, otherwise those report sections are labelled *pending*.

**Explain-it:** Why is TSR outcome-based but tool accuracy trajectory-based? Why can a 3-point
difference between B and C be meaningless?

## Phase 7 — Reliability, security, observability hardening

**Builds:** systematic fault-injection suite (each crash point in §8.3–8.4), prompt-injection
test corpus, redaction tests, structured logging with `run_id` correlation, `/metrics/summary`,
stuck-payout reconciler tests, import-linter rules for module boundaries, a basic latency profile.

**Exit criteria:** every failure in the specification's list (LLM timeout, invalid output, tool
failure, DB connection failure, missing customer, ambiguous invoice match, duplicate request,
policy rejection, approval rejection, retry exhaustion) has a test that asserts the final run
status *and* the database state.

## Phase 8 — Frontend

**Builds:** React + TypeScript (Vite), TanStack Query, React Router, types generated from
OpenAPI. Views: overview; task input (natural language + forms); sales; support; finance; run
timeline (steps, tools, policies, approvals, verified result); approval queue; audit viewer with
chain verification; benchmark dashboard (reads stored reports); errors/escalations.

**Exit criteria:** no hard-coded sample data. Every view reads the API, verified by running the
UI against a freshly seeded DB. Minimal component tests for the run timeline and approval actions.

## Phase 9 — Deployment and reproducibility

**Builds:** Dockerfile (multi-stage), `docker-compose.yml` (postgres+pgvector, api, worker,
frontend), `.env.example`, GitHub Actions (ruff, mypy, import-linter, pytest with a PostgreSQL
service container, frontend type-check + build), docs build (diagram rendering, handbook PDF +
DOCX from Markdown), README setup instructions tested from a clean clone.

**Exit criteria:** CI green on GitHub; setup instructions reproduced from scratch locally
(micromamba path) and in CI (Docker path). The Docker path is *not* runnable on this machine and
is labelled as such.

## Phase 10 — Final review

Engineering audit against the specification: bugs, missing tests, security weaknesses,
architectural weaknesses, unjustified complexity, misleading metrics, documentation gaps.
Critical findings are fixed before "MVP complete" is declared. The handbook is finished and its
evidence-dependent chapters are filled from real results.

---

## Handbook writing schedule

| Chapters | Writable when | Depends on |
|---|---|---|
| 2 (foundations), 21–30 (LLM/agent curriculum), 19 glossary (draft), 20 references | Now / any time | Nothing project-specific; references verified before inclusion |
| 1, 3, 6, 13, 14 (drafts) | After Phase 1 (from these docs) | Revised after implementation |
| 4, 5 (workflow deep dives, cross-workflow) | After Phase 3 | Implemented services and their tests |
| 7 (AI architecture), 9 (reliability) | After Phase 5 | Graph, executor, fault tests |
| 8 (stack justification), 15 (operations) | After Phase 9 | Actual chosen versions and CI |
| 10 (evaluation results), 11 (strengths), 12 (weaknesses) | After Phase 6–7 | **Measured** results only |
| 16, 17, 31 (interview handbooks) | After Phase 6, refined in Phase 10 | Answers cite real code and real numbers |
| 18 (learning roadmap) | Draft now, finalize in Phase 10 | Module names and experiments that exist |
