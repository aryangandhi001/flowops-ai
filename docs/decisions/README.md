# Architecture Decision Records

Each ADR records one significant decision: the context, the options considered, what was
chosen, the consequences (good and bad), and the conditions under which it should be
revisited. ADRs are never edited to change a decision. A new ADR supersedes the old one, so
the history of reasoning stays visible.

| ADR | Title | Status |
|---|---|---|
| [0001](ADR-0001-modular-monolith.md) | Modular monolith | Accepted |
| [0002](ADR-0002-postgresql-single-datastore.md) | PostgreSQL as the only datastore | Accepted |
| [0003](ADR-0003-langgraph-for-config-c.md) | LangGraph for the Config C graph; DB is source of truth | Accepted |
| [0004](ADR-0004-own-llm-client.md) | Own provider-independent LLM client | Accepted |
| [0005](ADR-0005-bounded-action-space.md) | Bounded action space for the LLM | Accepted |
| [0006](ADR-0006-single-write-path.md) | Single write path through the ToolExecutor | Accepted |
| [0007](ADR-0007-idempotency-and-gateway.md) | Three-level idempotency; simulated external gateway | Accepted |
| [0008](ADR-0008-sync-runs-and-outbox.md) | Synchronous runs; transactional outbox between departments | Accepted |
| [0009](ADR-0009-approvals.md) | Payload-bound, single-use, four-eyes approvals | Accepted |
| [0010](ADR-0010-structured-policy-authority.md) | Structured policies are authoritative; RAG only grounds | Accepted |
| [0011](ADR-0011-money-representation.md) | Money representation and immutable financial records | Accepted |
| [0012](ADR-0012-local-environment.md) | Local environment without Docker or root | Accepted |
| [0013](ADR-0013-outcome-based-evaluation.md) | Outcome-based deterministic evaluation | Accepted |
| [0014](ADR-0014-two-database-roles.md) | Two database roles: owner vs restricted application role | Accepted |
