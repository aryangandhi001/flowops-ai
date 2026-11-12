# FlowOps AI

An AI-assisted business workflow orchestration and evaluation platform connecting **Sales**,
**Customer Support** and **Finance** operations over one shared PostgreSQL database, with a
deterministic control layer (policies, approvals, idempotency, verification, audit) around
bounded LLM decisions, and **FlowOps-Bench**, a pre-registered evaluation comparing
deterministic automation, basic LLM tool calling and the FlowOps architecture.

## Status: Phase 1 of 10 complete (architecture only)

**No application code exists yet. No benchmark has been run. No results exist.**
Live status: [`docs/PROGRESS.md`](docs/PROGRESS.md).

## Read in this order
1. [`docs/architecture/01-architecture.md`](docs/architecture/01-architecture.md): system design
2. [`docs/architecture/02-data-model.md`](docs/architecture/02-data-model.md): shared data model and invariants
3. [`docs/architecture/03-state-machines.md`](docs/architecture/03-state-machines.md): run and entity lifecycles
4. [`docs/architecture/05-security-approvals.md`](docs/architecture/05-security-approvals.md): trust boundaries and approvals
5. [`docs/architecture/06-benchmark-design.md`](docs/architecture/06-benchmark-design.md): FlowOps-Bench (pre-registered)
6. [`docs/decisions/`](docs/decisions/): why each major choice was made
7. [`docs/architecture/08-implementation-plan.md`](docs/architecture/08-implementation-plan.md): phases and exit criteria

## Repository layout
```
backend/app/      FastAPI app: api, core, database, models, schemas, services, workflows,
                  agents, llm, retrieval, tools, policies, approvals, audit, observability, evaluation
backend/migrations/  Alembic        backend/tests/  pytest
frontend/         React + TypeScript dashboard
benchmark/        scenarios, fixtures/datasets, frozen manifests, reports (data only)
docs/             architecture, decisions (ADRs), diagrams, handbook, reports
experiments/      isolated learning experiments (not application dependencies)
scripts/          developer tooling
```
