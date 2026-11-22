# Real-browser tests (Playwright, Chromium)

`dashboard.spec.ts` drives the deployed dashboard like a person: password sign-in, adding a user,
the forced password change, a workflow run and its timeline, a guided form, resolving an
escalation, role-based navigation, sign-out. It fails on any browser console error, including a
Content-Security-Policy violation from Caddy's headers. Each screen is saved as a PNG.

`first-sale.spec.ts` is the Phase 11 acceptance test (gap P1): on a fresh install the admin imports
a price list and a customer list (CSV) and adds a sales rep and a finance analyst; the rep takes a
customer from lead to accepted quote; the analyst invoices the order and records the payment, which
the worker matches to the invoice (`E2E_EXPECT_WORKER=1` checks the invoice ends up paid). Forms
only: no free text, no model. It creates its own uniquely named products, company and users.

`screens.spec.ts` takes the documentation screenshots (desktop + phone) and runs an axe check; it
needs a development stack with demo data (`scripts/demo_activity.py`) and `E2E_SCREENS=1`.

CI (job `production`) runs it against the production stack over HTTPS and uploads the screenshots
and the HTML report as artifacts. The escalation it resolves is inserted by CI first (entity
`E2E-ESCALATION`, assigned to `support_agent`).

To run it against any deployment you administer:

```bash
cd frontend
npx playwright install chromium     # source scripts/env.sh first: browsers live on D: (PLAYWRIGHT_BROWSERS_PATH)
E2E_BASE_URL=https://flowops.example.com E2E_ADMIN_EMAIL=you@example.com \
E2E_ADMIN_PASSWORD='...' npx playwright test
```

It creates a support agent (`agent.<random>@example.com`) and a ticket; deactivate the agent
afterwards on a real system.
