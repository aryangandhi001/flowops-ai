# ADR-0008 — Synchronous run execution; transactional outbox between departments

- **Status:** Accepted · **Date:** 2026-11-12

## Context
Runs take seconds (LLM calls) and may pause for approval. Department hand-offs (order →
invoice; payment → reconciliation) must be durable and retryable.

## Options
- Run execution: (a) inline in the HTTP request; (b) queued, executed by workers, client polls.
- Hand-offs: (a) direct synchronous calls; (b) transactional outbox + worker; (c) message broker.

## Decision
Runs: (a), with hard limits (≤6 LLM calls, ≤8 tool calls, 120 s budget) and persistence from the
first step. Hand-offs: (b).

## Consequences
- ➕ One request, one trace: simple to debug and to teach. The client can still poll
  `GET /workflow-runs/{id}` if the connection drops.
- ➕ Outbox events commit atomically with the business change. A failed handler leaves a visible
  pending/dead event, never a silent gap.
- ➖ Long runs hold an API worker. Under concurrent load this caps throughput.
- ➖ Cross-department effects are eventually consistent (an invoice appears after the worker
  runs). The UI must show that.

## Revisit when
p95 run latency > ~30 s or concurrent runs exhaust API workers (move runs to the queue the
outbox already demonstrates); external consumers need events (add a broker fed from the outbox).
