// Real-browser tests of the deployed dashboard (Chromium). CI runs them against the production
// stack (deploy/compose.yaml, HTTPS via Caddy) after scripts/prod_smoke.py; see e2e/README.md.
import { defineConfig, devices } from "@playwright/test";
// Node provides process at run time; @types/node is not a dependency of the dashboard.
declare const process: { env: Record<string, string | undefined> };

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "e2e-report" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "https://localhost",
    // CI serves "localhost" with Caddy's internal CA; scripts/prod_smoke.py verifies TLS with it.
    ignoreHTTPSErrors: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    viewport: { width: 1360, height: 860 },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1360, height: 860 } } }],
});
