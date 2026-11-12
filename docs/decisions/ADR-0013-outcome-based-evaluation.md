# ADR-0013 — Outcome-based deterministic evaluation; trajectories as diagnostics

- **Status:** Accepted · **Date:** 2026-11-12

## Context
An AI workflow can produce a convincing answer while leaving the database wrong, or reach the
right state via an unexpected but valid route.

## Decision
Pass/fail is decided by deterministic checks of final database state, forbidden actions,
approval/escalation behaviour and global invariants. Tool selection and argument accuracy are
reported as diagnostics. No LLM judge decides pass/fail. Metrics, splits and fairness rules
are pre-registered in `06-benchmark-design.md` before any configuration exists.

## Consequences
- ➕ Results are reproducible and auditable; the grader cannot be "talked into" a pass.
- ➕ Valid alternative trajectories are not penalized.
- ➖ Requires precise ground truth per scenario (expensive to author; a ground-truth error is a
  benchmark bug).
- ➖ Says nothing about explanation quality unless measured separately.

## Revisit when
Tasks become open-ended enough that final state cannot be specified. Then: rubric-based human
evaluation, with LLM judges only as calibrated assistants.
