// Screenshots of every main screen with realistic data, on desktop and phone, plus an
// accessibility check (axe: no serious or critical violations). Runs against a development
// stack with demo data (scripts/demo_activity.py), signing in with development tokens:
//
//   E2E_SCREENS=1 E2E_BASE_URL=http://localhost:4173 npx playwright test e2e/screens.spec.ts
//
// Skipped otherwise (production has no development sign-in).
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

declare const process: { env: Record<string, string | undefined> };
const OUT = process.env.E2E_SCREENSHOTS ?? "e2e-screenshots";
test.skip(!process.env.E2E_SCREENS, "set E2E_SCREENS=1 against a development stack with demo data");


async function signIn(page: Page, who: string) {
  const response = await page.request.post("/api/v1/auth/dev-token", { data: { email: `${who}@flowops.local` } });
  expect(response.ok()).toBeTruthy();
  const { access_token } = (await response.json()) as { access_token: string };
  await page.addInitScript((t) => sessionStorage.setItem("flowops.token", t), access_token);
}

async function settle(page: Page) {
  await page.waitForLoadState("networkidle");
  await expect(page.locator('[role="status"][aria-label^="Loading"]')).toHaveCount(0, { timeout: 15_000 });
  await page.waitForTimeout(250);
}

async function shot(page: Page, name: string, full = true) {
  await settle(page);
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: full });
}

async function axe(page: Page, where: string) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${where}: ${v.id} (${v.nodes.length}) ${v.help}`)).toEqual([]);
}

test("sign-in page", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await shot(page, "01-sign-in", false);
  await axe(page, "sign-in");
});

test("finance manager: overview, approvals, activity, a run, audit", async ({ page }) => {
  await signIn(page, "finance.manager1");
  await page.goto("/");
  await expect(page.getByText("Activity, last 14 days")).toBeVisible();
  await shot(page, "02-overview");
  await axe(page, "overview");
  await page.goto("/approvals");
  await shot(page, "03-approvals");
  await axe(page, "approvals");
  await page.goto("/runs");
  await shot(page, "04-activity");
  await page.getByRole("row").filter({ hasText: "Rules (A)" }).filter({ hasText: "Awaiting approval" }).first().click();
  await expect(page.getByRole("region", { name: "Steps" })).toBeVisible();
  await shot(page, "05-run-detail");
  await axe(page, "run detail");
  await page.goto("/finance?tab=invoices");
  await page.getByRole("row").nth(1).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await shot(page, "06-finance-invoice", false);
  await page.goto("/audit");
  await page.getByRole("button", { name: "Verify the chain" }).click();
  await expect(page.getByText(/Chain intact/)).toBeVisible();
  await shot(page, "07-audit");
});

test("sales: pipeline, quote, customers, catalog", async ({ page }) => {
  await signIn(page, "sales.manager1");
  await page.goto("/sales?tab=quotes");
  await shot(page, "08-sales-quotes");
  await page.getByRole("row").filter({ hasText: "QT-1002" }).click();
  await expect(page.getByRole("dialog")).toContainText("Total");
  await shot(page, "09-quote-detail", false);
  await axe(page, "quote drawer");
  await page.goto("/sales?tab=opportunities");
  await page.getByRole("row").filter({ hasText: "Prospecting" }).first().click();
  await expect(page.getByRole("region", { name: "New quote" })).toBeVisible();
  await shot(page, "10-quote-builder", false);
  await page.goto("/customers");
  await shot(page, "11-customers");
  await page.getByRole("row").filter({ hasText: "Kaveri Textiles" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Kaveri Textiles");
  await shot(page, "12-company");
  await axe(page, "company page");
  await page.goto("/catalog");
  await shot(page, "13-catalog");
  await page.getByRole("button", { name: "Import" }).click();
  await expect(page.getByRole("dialog")).toContainText("Download template");
  await shot(page, "14-catalog-import", false);
});

test("support agent: tasks, refund form, escalations, tickets", async ({ page }) => {
  await signIn(page, "support.agent1");
  await page.goto("/tasks");
  await shot(page, "15-tasks");
  await axe(page, "tasks");
  await page.getByRole("button", { name: /Request a refund/ }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await shot(page, "16-refund-form", false);
  await page.keyboard.press("Escape");
  await page.goto("/escalations");
  await shot(page, "17-escalations");
  await page.goto("/support");
  await shot(page, "18-support-tickets");
});

test("finance: payouts to make (manual payout mode)", async ({ page }) => {
  await signIn(page, "finance.manager1");
  await page.goto("/finance?tab=refunds&filter=due");
  await expect(page.getByRole("row").filter({ hasText: "Payout due" }).first()).toBeVisible();
  await shot(page, "26-payouts-due");
  await axe(page, "payouts due");
  await page.getByRole("row").filter({ hasText: "Payout due" }).first().click();
  await expect(page.getByText("Approved: pay it from your bank")).toBeVisible();
  await expect(page.getByText("How the customer paid")).toBeVisible();
  await shot(page, "27-record-payout", false);
  await axe(page, "record payout drawer");
  await page.getByLabel("Bank reference (UTR)").fill("HDFCN52026102012345678");
  await page.getByRole("button", { name: "Record payout" }).click();
  await expect(page.getByRole("dialog", { name: /Record the payout for/ })).toBeVisible();
  await shot(page, "28-record-payout-confirm", false);
  await page.getByRole("button", { name: "Cancel" }).click();           // the demo keeps it due
  await page.goto("/finance?tab=refunds");
  await page.getByRole("row").filter({ hasText: "Processed" }).first().click();
  await expect(page.getByText("Bank payout")).toBeVisible();
  await shot(page, "29-refund-paid", false);
});

test("admin: users; error pages", async ({ page }) => {
  await signIn(page, "admin");
  await page.goto("/users");
  await shot(page, "19-users");
  await axe(page, "users");
  await page.goto("/this-page-does-not-exist");
  await expect(page.getByText("Page not found")).toBeVisible();
  await shot(page, "20-not-found", false);
});

test("sales rep: a page outside the role shows 403", async ({ page }) => {
  await signIn(page, "sales.rep1");
  await page.goto("/finance");
  await expect(page.getByText("You don't have access to this page")).toBeVisible();
  await shot(page, "21-forbidden", false);
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });

  test("overview, navigation drawer, a list as cards, a form", async ({ page }) => {
    await signIn(page, "finance.manager1");
    await page.goto("/");
    await shot(page, "22-phone-overview", false);
    await page.getByRole("button", { name: "Open navigation" }).click();
    await expect(page.getByRole("navigation", { name: "Main navigation" }).or(page.locator("aside.sidebar"))).toBeVisible();
    await page.waitForTimeout(300);
    await shot(page, "23-phone-navigation", false);
    await page.goto("/finance?tab=invoices");
    await shot(page, "24-phone-invoices", false);
    await page.goto("/approvals");
    await shot(page, "25-phone-approvals", false);
    await axe(page, "phone approvals");
    await page.goto("/finance?tab=refunds&filter=due");
    await page.getByRole("row").filter({ hasText: "Payout due" }).first().click();   // not the filter's <option>
    await expect(page.getByText("Approved: pay it from your bank")).toBeVisible();
    await shot(page, "30-phone-record-payout", false);
  });
});
