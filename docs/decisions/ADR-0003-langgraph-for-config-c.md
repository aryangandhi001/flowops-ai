# ADR-0003 — LangGraph for the Config C graph; the database is the source of truth

- **Status:** Accepted · **Date:** 2026-11-12

## Context
Config C is a multi-step pipeline with conditional branches, bounded retry and replan
cycles, and a pause for human approval that may last hours and survive restarts.

## Options
1. **Hand-written state machine** (enum + transition function + our own persistence).
2. **LangGraph** `StateGraph` with a PostgreSQL checkpointer and `interrupt()`.
3. **Autonomous agent loop** (LLM decides the next step) with tools.

## Decision
Option 2 for Config C's control flow only. Domain logic, policy, approvals and the executor stay
framework-free. LangGraph checkpoints are *resumption state*. The business database
(runs, steps, approvals, entities) is authoritative, and the executor re-reads approval state on
resume.

## Consequences
- ➕ Explicit nodes and conditional edges, which can be tested edge by edge. Checkpoint +
  interrupt + resume give durable pauses without custom persistence. Reducers make append-only
  state explicit.
- ➕ Shows the framework in a place where it earns its keep: durable human-in-the-loop pauses.
- ➖ A framework dependency with an evolving API. Mitigated by pinning versions and keeping it
  inside `workflows/graph.py`.
- ➖ Two state stores (checkpoint + DB) could disagree. Mitigated by treating the DB as truth
  and making nodes idempotent.
- ➖ For a pipeline this linear, option 1 would also work. LangGraph is justified by
  interrupt/resume and checkpointing, not by graph complexity. The handbook compares both
  honestly.

## Revisit when
The graph stays linear and interrupts are rarely used (then option 1 is simpler), or
LangGraph's checkpoint format or API changes cost more than they save.
