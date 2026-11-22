// Phase 11 acceptance (gap P1): on a fresh production install (policies only, no demo data) a
// business sets itself up and makes its first sale entirely through the dashboard's forms.
//
//   1. The admin imports the price list and the customer list (CSV) and adds a sales rep and a
//      finance analyst with temporary passwords.
//   2. The rep replaces the password, then: lead -> qualify -> opportunity -> quote from the
//      imported catalog -> issue -> customer accepted -> order.
//   3. The analyst replaces the password, invoices the order (or finds it already invoiced by the
//      worker), and records the customer's payment from the invoice.
//
// No free text and no model anywhere. Run against the production stack like dashboard.spec.ts:
//   E2E_BASE_URL=https://... E2E_ADMIN_EMAIL=... E2E_ADMIN_PASSWORD=... npx playwright test
// With the worker running (as in production), the payment is matched to the invoice
// automatically; E2E_EXPECT_WORKER=1 also checks that the invoice ends up paid.
import { expect, test, type Page } from "@playwright/test";

declare const process: { env: Record<string, string | undefined> };

const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL ?? "";
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? "";
const SHOTS = process.env.E2E_SCREENSHOTS ?? "e2e-screenshots";
const WORKER = Boolean(process.env.E2E_EXPECT_WORKER);
const id = Date.now().toString(36).toUpperCase();
const SKU = `PRN-${id}`;
const COMPANY = `Godavari Prints ${id}`;
const DOMAIN = `godavari-${id.toLowerCase()}.example`;
const REP = { email: `rep.${id.toLowerCase()}@example.com`, name: "Ravi Rep", temp: "temporary passphrase 2", own: "ravi's own long passphrase" };
const FIN = { email: `fin.${id.toLowerCase()}@example.com`, name: "Farah Finance", temp: "temporary passphrase 3", own: "farah's own long passphrase" };

const PRICE_LIST = `sku,name,unit_price,is_physical\n${SKU},Laser Printer 4000 (black),18500.00,yes\nSVC-${id},On-site setup,3000.00,no\n`;
const CUSTOMERS = "company_name,domain,industry,contact_name,contact_email,contact_phone,contact_title,customer,payment_terms_days\n"
  + `${COMPANY},${DOMAIN},Printing,Meera Iyer,meera@${DOMAIN},+91 98450 11223,Purchase head,yes,30\n`;

test.describe.configure({ mode: "serial" });
test.skip(!ADMIN_EMAIL || !ADMIN_PASSWORD, "set E2E_ADMIN_EMAIL and E2E_ADMIN_PASSWORD");

const consoleErrors: string[] = [];
let page: Page;
let orderNumber = "";
let invoiceNumber = "";

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
  page.on("pageerror", (e) => consoleErrors.push(String(e)));
});

test.afterAll(async () => {
  await page.close();
});

const nav = () => page.getByRole("complementary", { name: "Main navigation" });
const toast = (text: string | RegExp) => page.getByRole("status").filter({ hasText: text });
async function shot(name: string, full = true) {
  await page.waitForTimeout(400);                 // let drawers and dialogs finish sliding in
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: full });
}

async function signIn(email: string, password: string) {
  await page.goto("/");
  const form = page.getByRole("form", { name: "Sign in" });
  await form.getByLabel("Email").fill(email);
  await form.getByLabel("Password", { exact: true }).fill(password);
  await form.getByRole("button", { name: "Sign in" }).click();
}

async function firstSignIn(user: { email: string; temp: string; own: string; name: string }) {
  await signIn(user.email, user.temp);
  const form = page.getByRole("form", { name: "Change password" });
  await form.getByLabel("Current password").fill(user.temp);
  await form.getByLabel("New password", { exact: true }).fill(user.own);
  await form.getByLabel("Repeat new password").fill(user.own);
  await form.getByRole("button", { name: "Save new password" }).click();
  await expect(page.getByRole("heading", { name: new RegExp(`^Good (morning|afternoon|evening), ${user.name.split(" ")[0]}`) })).toBeVisible();
}

async function signOut() {
  await page.locator(".user-chip").click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("form", { name: "Sign in" })).toBeVisible();
}

async function importCsv(name: string, csv: string, rows: number) {
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Choose a CSV file").setInputFiles({ name, mimeType: "text/csv", buffer: Buffer.from(csv, "utf-8") });
  const ready = dialog.getByText(rows === 1 ? "The row is ready to import" : `All ${rows} rows are ready to import`);
  const lookalike = dialog.getByRole("cell", { name: /resembles existing/ }).first();
  await expect(ready.or(lookalike)).toBeVisible();
  if (await lookalike.isVisible()) {
    // A re-run on the same server: an earlier run's company has a similar name. Confirm, as a
    // person would after checking (the duplicate check itself is what flagged it).
    await dialog.getByLabel("Names that look similar to existing companies are different companies").check();
  }
  await expect(ready).toBeVisible();
  await dialog.getByRole("button", { name: `Import ${rows} row${rows === 1 ? "" : "s"}` }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
}

async function pick(field: string, search: string, scope = page) {
  const box = scope.getByRole("combobox", { name: field });
  await box.fill(search);
  await page.getByRole("option").filter({ hasText: search }).first().click();
}

async function addUser(user: { email: string; name: string; temp: string }, role: string) {
  await page.getByRole("button", { name: "Add user" }).click();
  const form = page.getByRole("form", { name: "Create user" });
  await form.getByLabel("Email").fill(user.email);
  await form.getByLabel("Name").fill(user.name);
  await form.getByLabel("Role").selectOption(role);
  await form.getByLabel("Temporary password").fill(user.temp);
  await page.getByRole("dialog").getByRole("button", { name: "Create user" }).click();
  await expect(toast(`Created ${user.email}`)).toBeVisible();
}

test("the admin imports the price list and the customer list", async () => {
  await signIn(ADMIN_EMAIL, ADMIN_PASSWORD);
  await nav().getByRole("link", { name: "Catalog" }).click();
  await page.getByRole("button", { name: /^Import/ }).first().click();
  await importCsv("price-list.csv", PRICE_LIST, 2);
  await expect(page.getByText(SKU, { exact: true })).toBeVisible();
  await shot("sale-01-catalog-imported");

  await nav().getByRole("link", { name: "Customers" }).click();
  await page.getByRole("button", { name: /^Import/ }).first().click();
  await importCsv("customers.csv", CUSTOMERS, 1);
  await expect(page.getByText(COMPANY)).toBeVisible();
  await shot("sale-02-customers-imported");
});

test("the admin adds a sales rep and a finance analyst", async () => {
  await nav().getByRole("link", { name: "Users" }).click();
  await addUser(REP, "sales_rep");
  await addUser(FIN, "finance_analyst");
  await signOut();
});

test("the rep takes the customer from lead to accepted quote", async () => {
  await firstSignIn(REP);
  await nav().getByRole("link", { name: "Sales" }).click();
  await page.getByRole("link", { name: "New lead" }).click();
  const lead = page.getByRole("dialog", { name: "Create a lead" });
  await lead.getByLabel("Company").fill(COMPANY);
  await pick("Product", SKU, lead);
  await lead.getByLabel("Quantity").fill("4");
  await lead.getByLabel("Budget (₹)").fill("80000");
  await lead.getByLabel("Contact email").fill(`meera@${DOMAIN}`);
  await lead.getByRole("button", { name: "Create lead" }).click();
  await expect(toast("Lead created")).toBeVisible();

  await page.getByRole("row", { name: new RegExp(COMPANY) }).click();
  await page.getByRole("button", { name: "Score and qualify" }).click();
  await page.getByRole("button", { name: "Create opportunity" }).click();
  await expect(toast("Opportunity created")).toBeVisible();

  // The app moves straight on: the new opportunity opens with the quote builder.
  await expect(page.getByRole("tab", { name: "Opportunities" })).toHaveAttribute("aria-selected", "true");
  const quote = page.getByRole("dialog", { name: COMPANY }).getByRole("region", { name: "New quote" });
  await pick("Product", SKU, quote);
  await quote.getByLabel("Qty").fill("4");
  await expect(quote.getByText("₹74,000.00").first()).toBeVisible();          // live total from the catalog price
  await shot("sale-03-quote-builder", false);   // a drawer: the viewport
  await quote.getByRole("button", { name: "Save draft quote" }).click();
  await expect(toast(/Quote QT-\d+ drafted/)).toBeVisible();

  await page.getByRole("button", { name: "Issue to customer" }).click();
  await page.getByRole("button", { name: "Customer accepted" }).click();
  const open = page.getByRole("button", { name: /^Open order ORD-\d+$/ });
  await expect(open).toBeVisible();
  orderNumber = (await open.textContent())!.replace("Open order ", "").trim();
  await shot("sale-04-quote-accepted", false);   // a drawer: the viewport
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  await signOut();
});

test("the analyst invoices the order and records the payment", async () => {
  await firstSignIn(FIN);
  await page.goto(`/support?tab=orders&open=${orderNumber}`);
  const drawer = page.getByRole("dialog", { name: orderNumber });
  const invoiceLink = drawer.getByRole("link", { name: /^INV-\d+$/ });
  const generate = drawer.getByRole("button", { name: "Generate invoice" });
  await expect(invoiceLink.or(generate)).toBeVisible();
  if (await generate.isVisible()) {
    await generate.click();                       // without a worker; in production it may be done already
    await expect(toast(/Invoice INV-\d+ created/)).toBeVisible();
  }
  await expect(invoiceLink).toBeVisible();
  invoiceNumber = (await invoiceLink.textContent())!.trim();
  await invoiceLink.click();

  const invoice = page.getByRole("dialog", { name: invoiceNumber });
  await expect(invoice.getByText(COMPANY)).toBeVisible();
  await invoice.getByRole("link", { name: "Record payment" }).click();
  const payment = page.getByRole("dialog", { name: "Record a payment" });
  await expect(payment.getByLabel("Amount (₹)")).toHaveValue("87320.00");     // 74,000 + 18 % GST, pre-filled
  await payment.getByLabel("Bank reference / UTR").fill(`UTR${id}`);
  await shot("sale-05-record-payment", false);   // a drawer: the viewport
  await payment.getByRole("button", { name: "Record payment" }).click();
  await expect(toast("Payment recorded")).toBeVisible();
});

test("with the worker running, the payment settles the invoice", async () => {
  test.skip(!WORKER, "set E2E_EXPECT_WORKER=1 when the worker runs (it does in production)");
  // Not the word "Paid" (the drawer's progress label says it too): the paid amount equals the
  // total, and the list's status column says Paid.
  await expect(async () => {
    await page.goto(`/finance?tab=invoices&open=${invoiceNumber}`);
    await expect(page.getByRole("dialog", { name: invoiceNumber }).getByText("₹87,320.00 of ₹87,320.00")).toBeVisible({ timeout: 2000 });
  }).toPass({ timeout: 60_000, intervals: [2000] });
  await expect(page.getByRole("row", { name: new RegExp(invoiceNumber) }).getByText("Paid", { exact: true })).toBeVisible();
  await shot("sale-06-invoice-paid", false);   // a drawer: the viewport
});

test("no console errors or Content-Security-Policy violations", async () => {
  expect(consoleErrors.filter((e) => !/Failed to load resource/.test(e))).toEqual([]);
});
