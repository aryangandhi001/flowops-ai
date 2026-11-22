# Changelog

All notable changes to FlowOps AI. Versions follow [Semantic Versioning](https://semver.org/).
The newest entry must match `backend/app/__init__.py`, `pyproject.toml` and
`frontend/package.json` (`backend/tests/test_version.py`). Each release is tagged `vX.Y.Z`;
RUNBOOK §7 rolls back to the previous tag.

## [1.0.0] — unreleased (Phase 11)

First release meant for a real business. It is tagged when Phase 11 is merged into `main`.

### Added
- Version reporting: `/healthz` and `/api/v1/auth/config` return the release version; the
  dashboard shows it in the user menu.
- Dependency and image scanning: Dependabot (Python, npm, GitHub Actions, Docker) and a `security`
  CI job (`pip-audit`, `npm audit`, Trivy).

### Earlier (before versioning)
- Phases 1-10 (2026-11-12 to 2026-11-21): data model, tools and ToolExecutor, policy engine,
  approvals, hash-chained audit, outbox, Configs A/B/C, FlowOps-Bench and the held-out comparison,
  hardening, dashboard, Docker/CI, final review.
- Production-readiness pass (2026-11-22, PR #2): password sign-in, rate limits, the `deploy/`
  production stack (HTTPS, backups, restore), escalation resolution, browser tests.
