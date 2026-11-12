# ADR-0007 — Three-level idempotency; simulated external gateway with its own transaction

- **Status:** Accepted · **Date:** 2026-11-12

## Context
Retries happen at every layer: browser, API client, orchestrator, outbox redelivery. A retry
must never create a second invoice, refund or allocation. Refund payouts cross a
transaction boundary we do not control.

## Decision
- Request level: `Idempotency-Key` per actor + request hash on `workflow_runs`.
- Operation level: deterministic key per (run, plan step, tool, canonical args) on
  `tool_executions`, unique among succeeded rows.
- Business level: natural unique constraints (one invoice per order, one live refund per
  ticket, unique payment reference, …). This level remains effective when independent requests race.
- The payout gateway is simulated behind `GatewayClient` on a separate connection and
  transaction, accepts an idempotency key, and can inject timeout-after-commit faults. Refunds
  pass through an explicit `processing` state; a reconciler completes stuck payouts.

## Consequences
- ➕ The "tool succeeded but we timed out before recording it" question has working code and
  tests behind its answer.
- ➖ More states and more code than a naive implementation.
- ➖ Simulating the gateway inside the same PostgreSQL instance is a teaching device. The
  separate transaction reproduces the failure mode, but not network partitions or
  provider-side bugs.

## Revisit when
Integrating a real provider: its own idempotency semantics and webhooks then replace the
simulation, and reconciliation must use its reporting API.
