# ADR-0014 — Two database roles: owner for schema, restricted role for the application

- **Status:** Accepted · **Date:** 2026-11-12

## Context
The first local setup had the application connect as the cluster's bootstrap superuser. That
role can disable triggers, delete invoices, truncate the audit log and change sequences. Two
of the system's core promises ("financial records are never deleted", "the audit log is
append-only") were therefore only conventions that application code had to respect, and a
bug, an LLM-proposed action that slipped past validation, or a leaked credential could break
them.

## Options
1. **One role** (superuser or schema owner) for everything. Simplest; enforcement lives only in
   application code.
2. **Two roles:** an owner that owns the schema and runs migrations/seeding, and a restricted
   application role that holds only the privileges the running service needs.
3. Row-level security policies per business role. Strong, but duplicates the RBAC layer inside
   PostgreSQL and is disproportionate for a single-tenant MVP.

## Decision
Option 2.

- `flowops` (owner): owns the databases and schema; runs Alembic and the seed loader (which
  needs `setval`).
- `flowops_app_role` (NOLOGIN group) receives grants in migration `0001`; `flowops_app`
  (LOGIN, used by the API and workers) is a member. Cluster roles are created by
  `scripts/db.sh`, not by Alembic, because roles are cluster-wide objects, not schema objects.
- Grants: `SELECT, INSERT, UPDATE` on tables; **no `DELETE` on any table**; on `audit_logs`
  only `INSERT, SELECT`; on the `invoice_balances` view only `SELECT`; on sequences `USAGE,
  SELECT` (so `nextval` works but `setval` does not). Default privileges cover future tables.
- Independently of grants, triggers reject `UPDATE`, `DELETE` and `TRUNCATE` on `audit_logs`
  for every role, including the owner.

## Consequences
- ➕ The guarantees above are enforced by PostgreSQL and verified by tests
  (`backend/tests/test_privileges.py`), not by code review.
- ➕ Test isolation works without `DELETE`: each test runs inside a rolled-back transaction.
- ➖ Anything that genuinely needs to remove data (benchmark resets, test-database rebuilds)
  must use the owner role and must not rely on `TRUNCATE audit_logs`. Benchmark resets
  recreate the database from a template instead (`06-benchmark-design.md` §7).
- ➖ Two sets of credentials to manage (`.env`, CI secrets).
- The audit chain is still **tamper-evident, not tamper-proof**: a superuser can drop the
  trigger. Anchoring chain heads outside the database remains the production step.

## Revisit when
Multi-tenancy arrives (then consider row-level security), or a managed database service
imposes its own role model.
