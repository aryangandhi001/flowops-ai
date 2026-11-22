# Screenshots

Taken by the browser tests on 2026-11-22 (Phase 11), at 1360×860 (desktop) and 390×844 (phone).

- `01`–`25`: every main screen with realistic data, by `frontend/e2e/screens.spec.ts` (which also
  runs an axe accessibility check) on a demo database filled by `scripts/demo_activity.py`
  (seed world + 34 requests and form actions; demo clock 20 Oct 2026, so dates are in October).
- `sale-01`–`sale-06`: the first sale on a fresh production install (policies only), by
  `frontend/e2e/first-sale.spec.ts`: price list and customer list imported, lead to accepted
  quote, invoice, payment matched by the worker. The same test runs in CI on every change.

Regenerate: see `frontend/e2e/README.md`.
