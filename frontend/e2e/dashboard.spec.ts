// The dashboard in a real browser against the production stack: password sign-in, the admin adds
// a user, forced password change, a workflow run and its timeline, resolving an escalation,
// role-limited navigation, sign-out. Screenshots of each screen go to E2E_SCREENSHOTS.
// Fails on any browser console error, including Content-Security-Policy violations.
import { expect, test, type Page } from "@playwright/test";
import { finishSignIn } from "./mfa";
// Node provides process at run time; @types/node is not a dependency of the dashboard.
declare const process: { env: Record<string, string | undefined> };

const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL ?? "";
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? "";
const ADMIN_TOTP = process.env.E2E_ADMIN_TOTP_SECRET;   // production: admins use two-step sign-in
const SHOTS = process.env.E2E_SCREENSHOTS ?? "e2e-screenshots";
const suffix = Date.now().toString(36);
const AGENT = { email: `agent.${suffix}@example.com`, name: "Asha Agent", temp: "temporary passphrase 1", own: "asha's own long passphrase" };

test.describe.configure({ mode: "serial" });
test.skip(!ADMIN_EMAIL || !ADMIN_PASSWORD, "set E2E_ADMIN_EMAIL and E2E_ADMIN_PASSWORD");

const consoleErrors: string[] = [];
let page: Page;

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
  page.on("pageerror", (e) => consoleErrors.push(String(e)));
});

test.afterAll(async () => {
  await page.close();
});

async function shot(name: string) {
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

async function signIn(email: string, password: string) {
  await page.goto("/");
  const form = page.getByRole("form", { name: "Sign in" });
  await form.getByLabel("Email").fill(email);
  await form.getByLabel("Password", { exact: true }).fill(password);
  await form.getByRole("button", { name: "Sign in" }).click();
}

async function signOut() {
  await page.locator(".user-chip").click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("form", { name: "Sign in" })).toBeVisible();
}

const nav = () => page.getByRole("complementary", { name: "Main navigation" });

test("sign-in page: password only, wrong password refused", async () => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByText(/Development sign-in/)).toHaveCount(0);
  await shot("01-sign-in");
  await signIn(ADMIN_EMAIL, "not the right password");
  await expect(page.getByRole("alert")).toContainText("invalid email or password");
});

test("admin signs in and sees the overview and admin navigation", async () => {
  await signIn(ADMIN_EMAIL, ADMIN_PASSWORD);
  await finishSignIn(page, ADMIN_TOTP);
  await expect(page.getByRole("heading", { name: /^Good (morning|afternoon|evening)/ })).toBeVisible();
  await expect(nav().getByRole("link", { name: "Users" })).toBeVisible();
  await expect(nav().getByRole("link", { name: "Audit log" })).toBeVisible();
  await shot("02-overview-admin");
});

test("admin adds a support agent with a temporary password", async () => {
  await nav().getByRole("link", { name: "Users" }).click();
  await expect(page.getByRole("heading", { name: "Users", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Add user" }).click();
  const form = page.getByRole("form", { name: "Create user" });
  await form.getByLabel("Email").fill(AGENT.email);
  await form.getByLabel("Name").fill(AGENT.name);
  await form.getByLabel("Role").selectOption("support_agent");
  await form.getByLabel("Temporary password").fill(AGENT.temp);
  await page.getByRole("dialog").getByRole("button", { name: "Create user" }).click();
  await expect(page.getByRole("status").filter({ hasText: `Created ${AGENT.email}` })).toBeVisible();
  const row = page.getByRole("row", { name: new RegExp(AGENT.email) });
  await expect(row).toContainText("Must change password");
  await shot("03-users");
});

test("audit page verifies the hash chain", async () => {
  await nav().getByRole("link", { name: "Audit log" }).click();
  await expect(page.getByRole("heading", { name: "Audit log" })).toBeVisible();
  await expect(page.getByText("user.create", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Verify the chain" }).click();
  await expect(page.getByText(/Chain intact/)).toBeVisible();
  await shot("04-audit");
  await signOut();
});

test("new user must replace the temporary password first", async () => {
  await signIn(AGENT.email, AGENT.temp);
  await expect(page.getByRole("heading", { name: "Choose a new password" })).toBeVisible();
  await shot("05-forced-password-change");
  const form = page.getByRole("form", { name: "Change password" });
  await form.getByLabel("Current password").fill(AGENT.temp);
  await form.getByLabel("New password", { exact: true }).fill(AGENT.own);
  await form.getByLabel("Repeat new password").fill(AGENT.own);
  await form.getByRole("button", { name: "Save new password" }).click();
  await expect(page.getByRole("heading", { name: /^Good (morning|afternoon|evening), Asha/ })).toBeVisible();
});

test("the agent's navigation follows the role", async () => {
  await expect(nav().getByRole("link", { name: "Support" })).toBeVisible();
  await expect(nav().getByRole("link", { name: "Users" })).toHaveCount(0);
  await expect(nav().getByRole("link", { name: "Audit log" })).toHaveCount(0);
  await page.goto("/users");
  await expect(page.getByRole("heading", { name: "You don't have access to this page" })).toBeVisible();
});

test("a free-text request runs as a workflow and its timeline opens", async () => {
  await nav().getByRole("link", { name: "Tasks" }).click();
  const request = "The barcode scanner at the front desk keeps jamming; please open a ticket.";
  await page.getByLabel("Request").fill(request);
  await page.getByLabel("Configuration").selectOption("deterministic");
  await page.getByRole("button", { name: "Submit" }).click();
  await expect(page.getByText(`“${request}”`)).toBeVisible();
  await expect(page.getByRole("region", { name: "Steps" })).toBeVisible();
  await shot("06-run-timeline");
});

test("a guided form opens a ticket through the executor", async () => {
  await nav().getByRole("link", { name: "Tasks" }).click();
  await page.getByRole("button", { name: /Open a support ticket/ }).click();
  const drawer = page.getByRole("dialog", { name: "Open a support ticket" });
  await drawer.getByLabel("Subject").fill("Printer offline");
  await drawer.getByLabel("What happened").fill("The second-floor printer shows offline since morning.");
  await drawer.getByLabel("Channel").selectOption("portal");
  await drawer.getByRole("button", { name: "Open ticket" }).click();
  await expect(page.getByRole("status").filter({ hasText: /Ticket TCK-\d+ opened/ })).toBeVisible();
  await nav().getByRole("link", { name: "Support" }).click();
  await expect(page.getByText("Printer offline")).toBeVisible();
  await shot("07-support-tickets");
});

test("the agent resolves an escalation from their queue", async () => {
  await nav().getByRole("link", { name: "Escalations" }).click();
  await expect(page.getByRole("heading", { name: "Escalations", exact: true })).toBeVisible();
  const card = page.locator("article").filter({ hasText: "E2E-ESCALATION" });
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Acknowledge" }).click();
  await page.getByLabel("Status").selectOption("acknowledged");
  const acked = page.locator("article").filter({ hasText: "E2E-ESCALATION" });
  await acked.getByRole("button", { name: "Resolve…" }).click();
  await acked.getByLabel("Outcome").selectOption("handled");
  await acked.getByLabel("What was done").fill("Called the customer and matched the order by date.");
  await shot("08-escalation-resolve");
  await acked.getByRole("button", { name: "Resolve", exact: true }).click();
  await page.getByLabel("Status").selectOption("resolved");
  await expect(page.locator("article").filter({ hasText: "E2E-ESCALATION" })).toContainText("matched the order by date");
  await shot("09-escalation-resolved");
});

test("sign-out returns to the sign-in page and the session is gone", async () => {
  await signOut();
  await page.goto("/support");
  await expect(page.getByRole("form", { name: "Sign in" })).toBeVisible();
});

test("no console errors or Content-Security-Policy violations", async () => {
  // The deliberate wrong-password 401 and the agent's 403 page are logged by Chromium as failed
  // resource loads; allow those.
  const unexpected = consoleErrors.filter((e) => !/401|403|Failed to load resource/.test(e));
  expect(unexpected).toEqual([]);
});
