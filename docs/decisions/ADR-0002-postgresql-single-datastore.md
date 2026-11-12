# ADR-0002 — PostgreSQL as the only datastore

- **Status:** Accepted · **Date:** 2026-11-12

## Context
We need relational integrity for money, a durable queue for cross-department hand-offs,
vector search over a few hundred policy chunks, and a queryable execution trace.

## Options
1. PostgreSQL for everything (JSONB, `pgvector`, `pg_trgm`, outbox table, trace tables).
2. PostgreSQL + a vector DB (e.g. Qdrant) + a broker (e.g. RabbitMQ) + a document DB for traces.
3. A document database as primary store.

## Decision
Option 1.

## Consequences
- ➕ One consistency boundary: an outbox event commits atomically with the business change. A
  separate broker would reintroduce the dual-write problem.
- ➕ CHECK constraints, partial unique indexes and FKs enforce invariants independently of
  application or LLM mistakes.
- ➕ Traces are SQL-queryable, so the benchmark can use them directly as evidence.
- ➖ A polled outbox has higher latency than push delivery and adds DB load.
- ➖ `pgvector` without an ANN index is exact but O(n). Fine at hundreds of chunks, not at millions.
- ➖ Everything shares one database's capacity.

## Revisit when
Vector corpus > ~10⁶ chunks or retrieval load competes with OLTP; event fan-out to external
consumers; trace volume makes the OLTP database the wrong home for observability data.
