# ADR-0006 — Single write path through the ToolExecutor

- **Status:** Accepted · **Date:** 2026-11-12

## Context
Audit coverage, policy enforcement and idempotency are only trustworthy if no write can
bypass them, including writes from UI forms and event handlers.

## Decision
Every business write is a registered tool executed by `ToolExecutor`, whether it comes from
an LLM-driven run, a deterministic run, a UI direct action (single-step `direct` run) or an
outbox handler (`system` principal). Services are never called for writes from anywhere else.
An import-linter rule enforces this.

## Consequences
- ➕ "100% audit coverage of business writes" becomes structural, and the benchmark measures it
  as a check, not a hope.
- ➕ One place to reason about authorization and approval.
- ➖ Slight overhead and indirection for simple UI actions.
- ➖ The executor is a critical component; it gets the densest tests.

## Revisit when
Never for business writes. Read paths deliberately do not go through the executor.
