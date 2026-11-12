# ADR-0001 — Modular monolith

- **Status:** Accepted · **Date:** 2026-11-12

## Context
Three business domains, an orchestration layer, an LLM integration and an evaluation harness
must share one consistent view of business data. One developer builds and maintains it.
Cross-domain operations (order → invoice → refund) need transactional integrity.

## Options
1. **Microservices** per domain (sales, support, finance, orchestrator), each with its own DB.
2. **Modular monolith**: one codebase and deployable image, internal module boundaries, one DB.
3. **Unstructured monolith.**

## Decision
Option 2. One image run as two process roles (`api`, `worker`), modules with enforced import
rules (`01-architecture.md §3`).

## Consequences
- ➕ Cross-domain invariants use database transactions and foreign keys, not distributed sagas
  across services.
- ➕ One deployment, one log stream, one trace store. Debuggable by one person.
- ➕ Module boundaries keep a later extraction possible: `tools` and `services` already form
  the seam.
- ➖ All modules scale together; a CPU- or I/O-heavy module affects the others.
- ➖ Boundaries are enforced by tooling and discipline, not the network. They can erode without
  the import-linter check.

## Revisit when
Separate teams need independent release cadence; one module needs very different scaling or
availability (e.g. LLM-bound orchestration at high volume); regulatory isolation of finance data
is required.
