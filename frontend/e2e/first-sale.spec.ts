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
//   4. (Phase 12, with the worker) The support agent marks the order shipped and delivered, opens
//      a ticket and requests a refund; the analyst processes it, finds it under "Payout due" (manual
//      payout mode: FlowOps moves no money), records the bank UTR, and the refund, credit note,
//      invoice and ticket all show the result.
//
// No free text and no model anywhere. Run against the production stack like dashboard.spec.ts:
//   E2E_BASE_URL=https://... E2E_ADMIN_EMAIL=... E2E_ADMIN_PASSWORD=... npx playwright test
// With the worker running (as in production), the payment is matched to the invoice
// automatically; E2E_EXPECT_WORKER=1 also checks that the invoice ends up paid.
import { expect, test, type Page } from "@playwright/test";
import { enterCode, finishSignIn, noteUsed, readSetupSecret, totp } from "./mfa";

declare const process: { env: Record<string, string | undefined> };

const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL ?? "";
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? "";
const ADMIN_TOTP = process.env.E2E_ADMIN_TOTP_SECRET;   // production: admins use two-step sign-in
const SHOTS = process.env.E2E_SCREENSHOTS ?? "e2e-screenshots";
const WORKER = Boolean(process.env.E2E_EXPECT_WORKER);
const MAILPIT = process.env.E2E_MAILPIT_URL ?? "";        // CI: a mail catcher receives FlowOps' email
const id = Date.now().toString(36).toUpperCase();
const SKU = `PRN-${id}`;
const COMPANY = `Godavari Prints ${id}`;
const DOMAIN = `godavari-${id.toLowerCase()}.example`;
const REP = { email: `rep.${id.toLowerCase()}@example.com`, name: "Ravi Rep", temp: "temporary passphrase 2", own: "ravi's own long passphrase" };
const FIN = { email: `fin.${id.toLowerCase()}@example.com`, name: "Farah Finance", temp: "temporary passphrase 3", own: "farah's own long passphrase" };
const MGR = { email: `mgr.${id.toLowerCase()}@example.com`, name: "Meera Manager", temp: "temporary passphrase 5", own: "meera's own long passphrase" };
const AGENT = { email: `agent.${id.toLowerCase()}@example.com`, name: "Sunil Support", temp: "temporary passphrase 4", own: "sunil's own long passphrase" };
const UTR = `HDFCN5${id}0001`.slice(0, 22);
const EXT = `TLY/2026/${id}`;          // an invoice still open in the accounting software
let mgrSecret: string | undefined;     // the finance manager's MFA secret, once set up

const PRICE_LIST = `sku,name,unit_price,is_physical\n${SKU},Laser Printer 4000 (black),18500.00,yes\nSVC-${id},On-site setup,3000.00,no\n`;
const CUSTOMERS = "company_name,domain,industry,contact_name,contact_email,contact_phone,contact_title,customer,payment_terms_days\n"
  + `${COMPANY},${DOMAIN},Printing,Meera Iyer,meera@${DOMAIN},+91 98450 11223,Purchase head,yes,30\n`;

test.describe.configure({ mode: "serial" });
test.skip(!ADMIN_EMAIL || !ADMIN_PASSWORD, "set E2E_ADMIN_EMAIL and E2E_ADMIN_PASSWORD");

const consoleErrors: string[] = [];
let page: Page;
let orderNumber = "";
let invoiceNumber = "";
let ticketNumber = "";
let refundNumber = "";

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

/** Wait until the mail catcher holds an email to ``address`` whose subject matches. */
async function emailTo(address: string, subject: RegExp) {
  await expect(async () => {
    const r = await page.request.get(`${MAILPIT}/api/v1/messages?limit=200`);
    const body = (await r.json()) as { messages: { Subject: string; To: { Address: string }[] }[] };
    const found = body.messages.some((m) => m.To.some((t) => t.Address === address) && subject.test(m.Subject));
    expect(found, `an email to ${address} matching ${subject}`).toBe(true);
  }).toPass({ timeout: 90_000, intervals: [3000] });
}

/** The plain-text body of the newest email to ``address`` whose subject matches. */
async function latestEmailText(address: string, subject: RegExp): Promise<string> {
  let id = "";
  await expect(async () => {
    const r = await page.request.get(`${MAILPIT}/api/v1/messages?limit=200`);
    const body = (await r.json()) as { messages: { ID: string; Subject: string; To: { Address: string }[] }[] };
    id = body.messages.find((m) => m.To.some((t) => t.Address === address) && subject.test(m.Subject))?.ID ?? "";
    expect(id, `an email to ${address} matching ${subject}`).not.toBe("");
  }).toPass({ timeout: 90_000, intervals: [3000] });
  const message = (await (await page.request.get(`${MAILPIT}/api/v1/message/${id}`)).json()) as { Text: string };
  return message.Text;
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
  await finishSignIn(page, ADMIN_TOTP);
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

test("the admin adds a sales rep, a finance analyst and a support agent", async () => {
  await nav().getByRole("link", { name: "Users" }).click();
  await addUser(REP, "sales_rep");
  await addUser(FIN, "finance_analyst");
  await addUser(AGENT, "support_agent");
  await addUser(MGR, "finance_manager");
  await signOut();
});

test("the finance manager must set up two-step sign-in, then signs in with a code", async () => {
  // A finance manager approves money, so the dashboard asks for MFA after the password change
  // (production: Settings.mfa_roles). Skipped on stacks that do not require it.
  await signIn(MGR.email, MGR.temp);
  const change = page.getByRole("form", { name: "Change password" });
  await change.getByLabel("Current password").fill(MGR.temp);
  await change.getByLabel("New password", { exact: true }).fill(MGR.own);
  await change.getByLabel("Repeat new password").fill(MGR.own);
  await change.getByRole("button", { name: "Save new password" }).click();
  const setUp = page.getByRole("heading", { name: "Set up two-step sign-in" });
  const overview = page.getByRole("heading", { name: /^Good (morning|afternoon|evening), Meera/ });
  await expect(setUp.or(overview)).toBeVisible();
  test.skip(!(await setUp.isVisible()), "this stack does not require MFA for finance managers");
  await shot("sale-02a-mfa-required", false);
  await page.getByRole("button", { name: "Start set-up" }).click();
  await expect(page.getByRole("img", { name: "QR code for your authenticator app" })).toBeVisible();
  await shot("sale-02b-mfa-scan", false);
  const secret = await readSetupSecret(page);
  mgrSecret = secret;
  const step = Math.floor(Date.now() / 30_000);
  noteUsed(secret, step);
  await page.getByLabel("6-digit code from the app").fill(totp(secret, step));
  await page.getByRole("button", { name: "Turn on two-step sign-in" }).click();
  await expect(page.getByRole("list", { name: "Recovery codes" })).toBeVisible();
  await shot("sale-02c-mfa-recovery-codes", false);
  await page.getByLabel(/I have saved these codes/).check();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(overview).toBeVisible();
  await signOut();
  await signIn(MGR.email, MGR.own);
  await expect(page.getByRole("heading", { name: "Two-step sign-in" })).toBeVisible();
  await shot("sale-02d-mfa-code-step", false);
  await enterCode(page, secret);
  await expect(overview).toBeVisible();
  await signOut();
});

test("the finance manager imports an invoice still open in Tally and it gets paid", async () => {
  // Opening balances (Phase 13): bring receivables from the accounting software, then a payment
  // naming the accounting number settles it.
  test.setTimeout(120_000);                       // two-step sign-in + import + up to 60 s for the worker
  await signIn(MGR.email, MGR.own);
  await finishSignIn(page, mgrSecret);
  await page.goto("/finance?tab=invoices");
  await page.getByRole("button", { name: "Import open invoices" }).click();
  await importCsv("open-invoices.csv",
    `Invoice No,Party Name,Invoice Date,Bill Amount,Received\n${EXT},${COMPANY},15-10-2026,"50,000.00",20000\n`, 1);
  await page.getByPlaceholder(/Search invoice/).fill(EXT);
  const row = page.getByRole("row").filter({ hasText: "Opening balance" }).first();
  await expect(row).toBeVisible();
  await row.click();
  const drawer = page.getByRole("dialog").filter({ hasText: EXT });
  await expect(drawer.getByText("from your accounting software")).toBeVisible();
  const opening = (await drawer.textContent())!.match(/INV-\d+/)![0];   // FlowOps' own number
  const imported = toast("Open invoices imported");
  if (await imported.isVisible()) await imported.getByRole("button", { name: "Dismiss" }).click();
  await expect(imported).toHaveCount(0);           // it would cover the drawer's Record payment button
  await shot("sale-02e-opening-balance", false);
  await drawer.getByRole("link", { name: "Record payment" }).click();
  const payment = page.getByRole("dialog", { name: "Record a payment" });
  await expect(payment.getByLabel("Amount (₹)")).toHaveValue("30000.00");   // 50,000 - 20,000 received
  await payment.getByLabel("Bank reference / UTR").fill(`UTR${id}OB`);
  await payment.getByLabel("Memo").fill(`balance against ${EXT}`);
  await payment.getByRole("button", { name: "Record payment" }).click();
  await expect(toast("Payment recorded")).toBeVisible();
  if (WORKER) {
    await expect(async () => {
      await page.goto(`/finance?tab=invoices&open=${opening}`);
      await expect(page.getByRole("dialog", { name: opening }).getByText("₹30,000.00 of ₹30,000.00")).toBeVisible({ timeout: 2000 });
    }).toPass({ timeout: 60_000, intervals: [2000] });
  }
  await page.goto("/");                           // close the invoice drawer (its overlay covers the user menu)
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

test("the support agent delivers the order, opens a ticket and requests a refund", async () => {
  test.skip(!WORKER, "needs the paid invoice (worker)");
  await page.goto("/");                           // close the invoice drawer left open above
  await signOut();
  await firstSignIn(AGENT);
  await page.goto(`/support?tab=orders&open=${orderNumber}`);
  const order = page.getByRole("dialog", { name: orderNumber });
  await order.getByRole("button", { name: "Mark shipped" }).click();
  await expect(toast(`${orderNumber} marked shipped`)).toBeVisible();
  await order.getByRole("button", { name: "Mark delivered…" }).click();
  await page.getByRole("dialog", { name: `Mark ${orderNumber} delivered` }).getByRole("button", { name: "Mark delivered" }).click();
  await expect(toast(`${orderNumber} marked delivered`)).toBeVisible();

  await page.goto("/tasks?action=ticket");
  const ticket = page.getByRole("dialog", { name: "Open a support ticket" });
  await pick("Customer", COMPANY, ticket);
  await pick("Order", orderNumber, ticket);
  await ticket.getByLabel("Subject").fill("One printer arrived with a cracked tray");
  await ticket.getByLabel("What happened").fill("The paper tray of one of the four printers is cracked; the customer wants a refund for it.");
  await ticket.getByRole("button", { name: "Open ticket" }).click();
  const opened = toast(/Ticket TCK-\d+ opened/);
  await expect(opened).toBeVisible();
  ticketNumber = (await opened.textContent())!.match(/TCK-\d+/)![0];

  await page.goto("/tasks?action=refund");
  const refund = page.getByRole("dialog", { name: "Request a refund" });
  await pick("Invoice", invoiceNumber, refund);
  await refund.getByLabel("Amount (₹)").fill("5900.00");
  await pick("Related ticket", ticketNumber, refund);
  await refund.getByRole("button", { name: "Request refund" }).click();
  await expect(page.getByRole("dialog", { name: "Request a refund" })).toHaveCount(0);
  await page.goto(`/finance?tab=refunds`);
  const row = page.getByRole("row").filter({ hasText: invoiceNumber }).first();
  await expect(row).toBeVisible();
  refundNumber = (await row.getByRole("cell").first().textContent())!.trim();
  await signOut();
});

test("finance processes the refund and records the bank payout", async () => {
  test.skip(!WORKER, "needs the paid invoice (worker)");
  await signIn(FIN.email, FIN.own);
  await expect(page.getByRole("heading", { name: /^Good (morning|afternoon|evening), Farah/ })).toBeVisible();
  await page.goto(`/finance?tab=refunds&open=${refundNumber}`);
  await page.getByRole("dialog", { name: refundNumber }).getByRole("button", { name: "Process refund" }).click();
  await expect(toast(`Refund ${refundNumber} processed`)).toBeVisible();     // within the limit: no approval
  if (MAILPIT) await emailTo(FIN.email, new RegExp(`^Refund to pay: ${refundNumber} `));   // the worker emails finance

  await page.goto("/finance?tab=refunds&filter=due");
  await page.getByRole("row").filter({ hasText: refundNumber }).click();
  const drawer = page.getByRole("dialog", { name: refundNumber });
  await expect(drawer.getByText("Approved: pay it from your bank")).toBeVisible();
  await expect(drawer.getByText(`UTR${id}`)).toBeVisible();                   // how the customer paid
  await drawer.getByLabel("Bank reference (UTR)").fill(UTR);
  await shot("sale-07-record-payout", false);
  await drawer.getByRole("button", { name: "Record payout" }).click();
  const confirm = page.getByRole("dialog", { name: `Record the payout for ${refundNumber}?` });
  await expect(confirm.getByText(UTR)).toBeVisible();
  await confirm.getByRole("button", { name: "Yes, mark it paid" }).click();
  await expect(toast(`Refund ${refundNumber} marked paid`)).toBeVisible();

  await page.goto(`/finance?tab=refunds&open=${refundNumber}`);
  const paid = page.getByRole("dialog", { name: refundNumber });
  await expect(paid.getByText("Bank payout")).toBeVisible();
  await expect(paid.getByText(UTR)).toBeVisible();
  await expect(paid.locator(".pill", { hasText: "Processed" })).toBeVisible();
  await shot("sale-08-refund-paid", false);

  await page.goto("/finance?tab=credit");
  await expect(page.getByRole("row").filter({ hasText: refundNumber })).toBeVisible();   // the paired credit note
  await page.goto(`/finance?tab=invoices&open=${invoiceNumber}`);
  await expect(page.getByRole("dialog", { name: invoiceNumber }).getByText("₹5,900.00")).toHaveCount(2);   // refunded and credited
  await page.goto(`/support?tab=tickets&open=${ticketNumber}`);
  const resolved = page.getByRole("dialog", { name: /One printer arrived/ });
  await expect(resolved.locator(".pill", { hasText: "Resolved" })).toBeVisible();     // the status, not the row label
  await expect(resolved.getByText("Refund", { exact: true })).toBeVisible();        // resolution type
});

test("the rep forgot the password and resets it from the emailed link", async () => {
  test.skip(!MAILPIT, "set E2E_MAILPIT_URL (CI runs a mail catcher)");
  await page.goto("/");
  await signOut();
  await page.getByRole("link", { name: "Forgot your password?" }).click();
  const ask = page.getByRole("form", { name: "Request a password reset" });
  await ask.getByLabel("Email").fill(REP.email);
  await ask.getByRole("button", { name: "Send the link" }).click();
  await expect(page.getByText("Check your email")).toBeVisible();
  await shot("sale-09-reset-link-sent", false);

  const text = await latestEmailText(REP.email, /^Reset your FlowOps password$/);
  const link = text.match(/https?:\/\/\S+\/reset-password\?token=[\w-]+/)?.[0];
  expect(link, "the reset link in the email").toBeTruthy();
  await page.goto(link!);
  const form = page.getByRole("form", { name: "Choose a new password" });
  const renewed = "ravi's renewed long passphrase";
  await expect(form).toBeVisible();
  await shot("sale-10-choose-new-password", false);
  await form.getByLabel("New password", { exact: true }).fill(renewed);
  await form.getByLabel("Repeat new password").fill(renewed);
  await form.getByRole("button", { name: "Save new password" }).click();
  await expect(page.getByText("Password changed", { exact: true })).toBeVisible();   // title, not the message
  await page.getByRole("button", { name: "Sign in" }).click();
  await signIn(REP.email, renewed);
  await expect(page.getByRole("heading", { name: /^Good (morning|afternoon|evening), Ravi/ })).toBeVisible();
});

test("the admin opens System health on the live stack", async () => {
  await signOut();
  await signIn(ADMIN_EMAIL, ADMIN_PASSWORD);
  await finishSignIn(page, ADMIN_TOTP);
  await nav().getByRole("link", { name: "System health" }).click();
  await expect(page.getByRole("heading", { name: "System health" })).toBeVisible();
  await expect(page.getByText("Background worker", { exact: true })).toBeVisible();
  await expect(page.getByText("Nightly backup", { exact: true })).toBeVisible();
  await shot("sale-11-system-health");
});

test("no console errors or Content-Security-Policy violations", async () => {
  expect(consoleErrors.filter((e) => !/Failed to load resource/.test(e))).toEqual([]);
});
