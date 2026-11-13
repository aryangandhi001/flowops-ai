# 22. Glossary and References

> **Chapter status.** Covers the terms and sources used in Chapters 1–4 and 12–18. LLM, RAG and
> agent terms and their papers are added in Phases 4–5. The external reference list is kept in
> `docs/handbook/references.md`; links are checked before each release build.

## 22.1 Glossary

| Term | Meaning (as used in FlowOps) |
|---|---|
| ACID | Atomicity, consistency, isolation, durability: the guarantees of a database transaction |
| Alembic | Schema-migration tool for SQLAlchemy; each revision has `upgrade()` and `downgrade()` |
| Approval request | A row that freezes one exact action payload (and its SHA-256) for a human decision; single-use, four-eyes, expiring |
| ASGI | Python's asynchronous server/application interface; uvicorn is the server, FastAPI the app |
| Audit log | Append-only, hash-chained record of every business write and blocked attempt |
| Bounded action space | Code computes the eligible actions; the LLM may only choose among them (ADR-0005) |
| Business number | Human-readable identifier such as `INV-1001`, assigned by a database sequence |
| CHECK constraint | A boolean rule on a row's columns that the database enforces on every write |
| Compensation | A new, audited action that semantically undoes an earlier one (e.g. cancelling an order); never a deletion |
| Confused deputy | A privileged component tricked into acting for someone without that privilege |
| Config A / B / C | Deterministic automation / basic LLM tool calling / the FlowOps architecture: the three benchmark configurations |
| Dependency injection | Passing collaborators (session, clock, user) into code instead of creating them inside it |
| Escalation | A recorded hand-off of a decision the system declined to make, with a reason code |
| Four-eyes rule | The approver must be a different person from the requester |
| Held-out set | Scenarios never used during development; hash-frozen before the first run |
| Idempotency | Repeating an operation has the same effect as doing it once |
| Isolation level | How much concurrent transactions can see of each other (read committed, repeatable read, serializable) |
| JWT | JSON Web Token: signed claims (`sub`, `exp`, …) in `header.payload.signature` form |
| MVCC | Multi-version concurrency control: PostgreSQL keeps row versions so readers and writers do not block |
| Optimistic locking | A `version` column checked in each UPDATE; a concurrent change makes the update match zero rows |
| Outbox (transactional) | Event rows written in the same transaction as the business change, processed later by a worker |
| Partial unique index | Uniqueness enforced only among rows matching a WHERE condition |
| pass@1, pass^k | Expected single-run success; fraction of scenarios where all k runs succeed |
| Problem+json | RFC 9457 error format: `type`, `title`, `status`, `detail` (+ FlowOps `code`) |
| RBAC | Role-based access control: permissions attached to roles, roles to users |
| Readiness / liveness | "Can it serve now?" vs "is the process alive?" probes |
| SecretStr | Pydantic type that hides its value in reprs and logs |
| Savepoint | A nested point inside a transaction that can be rolled back on its own |
| TSR | Task success rate: the share of scenario-runs whose final database state is fully correct |
| `use_alter` | SQLAlchemy flag: create this foreign key with `ALTER TABLE` after the tables, to break reference cycles |
| Wilson interval | A confidence interval for a proportion that stays within [0, 1] and behaves well near 0 and 1 |

## 22.2 Key equations

- Invoice outstanding: $\text{outstanding} = \text{total} - \text{credited} - (\text{paid} - \text{refunded})$
- Task success rate: $\text{TSR} = \frac{1}{N}\sum_i s_i$
- Cost per successful task: $\text{CPST} = \sum_i \text{cost}_i / \sum_i s_i$
- Exponential backoff: $d_n = d_0 \cdot 2^n$ (plus jitter)

## 22.3 References

The full list, separated into official documentation, standards and papers, is in
`docs/handbook/references.md`.
