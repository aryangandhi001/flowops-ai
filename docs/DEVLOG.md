# Development Log

Chronological record of what was built, why, what broke and what was learned. Newest entry last.

---

## 2026-11-12 — Phase 1: requirements and architecture

**Context inspected.** No prior FlowOps code anywhere on the machine (confirmed by the owner:
build from scratch). Environment: system Python 3.10, no Docker, no root, no PostgreSQL, no LLM
credentials, `/home` 96% full (1.9 GB free), ROS Humble on `PYTHONPATH`, Node 22/24 via nvm,
LibreOffice present, pandoc absent.

**Built.** Architecture package only, no application code:
- `docs/architecture/01-architecture.md`: context, modules and dependency rules, configs A/B/C
  as an ablation, Config C pipeline and LLM boundary, tool execution pipeline, idempotency,
  transactions, external side effects, outbox, approvals, audit, observability.
- `02-data-model.md`: 29 tables, three ER diagrams, constraints and invariants per table.
- `03-state-machines.md`: run lifecycle, Config C graph, 9 entity state machines, compensation strategy.
- `04-api-contracts.md`: endpoints, idempotency semantics, error model.
- `05-security-approvals.md`: trust boundaries, RBAC matrix, approval rules, 12 bypass tests,
  prompt-injection defense in depth, resource limits.
- `06-benchmark-design.md`: scenario format, splits, **pre-registered metric definitions**, fairness rules.
- `07-risks.md`, `08-implementation-plan.md`, 13 ADRs, handbook outline.

**Key decisions and why** (details in ADRs):
1. Configs A/B/C are designed as an *ablation*: A = C minus LLM understanding, B = C minus the
   control layer. B keeps ordinary auth/RBAC/DB constraints so the comparison isolates the
   orchestration layer instead of beating a strawman.
2. The LLM chooses among deterministically computed options; it never builds money amounts or ids.
3. Every business write goes through one executor, so audit coverage is structural.
4. Approvals bind to a payload hash, are single-use and four-eyes, and are enforced in code and DB.
5. Benchmark metrics were fixed before any system exists, to prevent goalpost drift.

**Notable finding.** Current Claude models reject `temperature`/`top_p` parameters, so
greedy decoding cannot be forced. The design treats nondeterminism as a given (repeated runs,
pass^k) rather than assuming temperature 0 fixes it.

**Not done / open:** decisions D1–D4 in `PROGRESS.md`.
