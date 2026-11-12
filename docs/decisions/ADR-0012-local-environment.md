# ADR-0012 — Local environment without Docker or root

- **Status:** Accepted · **Date:** 2026-11-12

## Context
The development machine has system Python 3.10, no Docker, no root access, no PostgreSQL, and
~1.9 GB free on `/home`.

## Options
1. `pgserver` pip wheel (bundles PostgreSQL + pgvector). Last released June 2024.
2. **micromamba + conda-forge**: user-space Python 3.12, PostgreSQL 16, pgvector, maintained
   packages; uv manages Python dependencies and the lockfile inside that environment.
3. Ask for Docker/root installation.

## Decision
Option 2, with option 1 as fallback. Docker artifacts are still written for CI and other
machines, and are labelled untested locally.

## Consequences
- ➕ No root needed; current, maintained PostgreSQL; the same major version as CI.
- ➖ Local and CI environments differ in packaging (conda vs Docker image). Mitigated by pinning
  the PostgreSQL major version and running the full test suite in both.
- ➖ Disk budget is tight. Caches are cleaned after install and free space is checked.

## Revisit when
Docker becomes available locally (then use Compose everywhere).
