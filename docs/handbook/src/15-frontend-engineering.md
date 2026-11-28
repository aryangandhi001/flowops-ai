# 15. Frontend Engineering

> **Chapter status.** **Implemented · Tested.** Built in Phase 8 (2026-11-21) and **rebuilt in
> Phase 11 (2026-11-22)** after the owner judged the first version "not attractive or
> professional". A React + TypeScript dashboard in `frontend/`: 15 screens, a design system,
> guided forms for the whole sale, CSV imports, a desktop and phone layout, and one error model
> for every failure. Tests: 35 component and client tests (Vitest); a backend "UI contract" test;
> **17 real-browser tests (Playwright, Chromium)** run in CI against the HTTPS production stack
> (11 flows plus the **fresh-install sale**, §15.11); 7 screenshot tests with an **axe
> accessibility check** (0 serious or critical findings). Screenshots: `docs/screenshots/`.

## 15.1 What the dashboard is for

The dashboard is the human side of FlowOps: where people do their daily work (open a ticket,
request a refund, quote a customer, record a payment), approve what needs four eyes, handle what
the system escalated, and check the audit trail. It holds **no business logic and no secrets**.
Every decision is made by the backend; the dashboard is a set of forms and views. That is
deliberate. If the UI could compute a refund amount or skip an approval, the guarantees of
Chapters 10–14 would depend on JavaScript running in a browser the business does not control.

| Screen | Route | For | Writes (all through the executor) |
|---|---|---|---|
| Overview | `/` | greeting, what waits for you, 14-day activity chart (auditors), recent activity | — |
| Tasks | `/tasks` | guided forms (ticket, refund, payment, lead); free text secondary | direct actions; `POST /workflow-runs` |
| Activity, run detail | `/runs`, `/runs/:id` | every request and form action, readable timeline | — |
| Approvals | `/approvals` | what your role may decide: subject, amount, requester, policy | `POST /approvals/{id}/decision` |
| Escalations | `/escalations` | cases handed to a person, by queue | acknowledge, resolve |
| Sales | `/sales` | leads → opportunities → quotes, all in drawers | qualify, opportunity, quote, issue, accept |
| Customers | `/customers`, `/customers/:id` | companies, contacts, terms; company page with history | add/edit company, contact, customer; CSV import |
| Catalog | `/catalog` | products and prices | add/edit product; CSV import |
| Support | `/support` | tickets and orders | generate invoice (order drawer) |
| Finance | `/finance` | invoices, refunds, credit notes | process refund; record payment (pre-filled) |
| Users | `/users` | accounts and roles (admin) | create, role, deactivate, reset |
| Audit log | `/audit` | the hash-chained trail, with names and numbers | verify the chain |
| Benchmark | `/benchmark` | the FlowOps-Bench reports (auditors) | — |
| Account | `/account` | change password | change password |
| 403 / 404 | any | a page outside your role; an unknown link | — |

## 15.2 Architecture and the design system

```mermaid
flowchart TB
  U["Views (React) in AppShell: sidebar, search, user menu"] --> Q["TanStack Query: server state (cache, refetch, keyset pages, retries)"]
  U --> F["useAction: one Idempotency-Key per submission"]
  Q --> C["api/client.ts: Bearer token, problem+json → ApiError (code, request id, Retry-After)"]
  F --> C
  C --> E["Caddy (production) or Vite proxy (dev): /api → API, one origin"]
  E --> A["FastAPI: typed read models; every write through the ToolExecutor"]
  A --> O["OpenAPI document"]
  O -. "make frontend-types" .-> T["src/api/schema.ts (generated types)"]
  T -. "imported by" .-> U
```

*Figure 15.1 — The dashboard's data flow. The dotted path runs at build time: the backend's
schema becomes the frontend's types, so a renamed field breaks `npm run typecheck`.*

**Stack** (`frontend/package.json`): Vite 8, React 19, TypeScript 5.9 (strict, with
`noUncheckedIndexedAccess`), TanStack Query 5, React Router 7, Vitest 5 with Testing Library,
Playwright with `@axe-core/playwright`. Phase 11 added only two runtime dependencies:
`lucide-react` (icons, tree-shaken) and `@fontsource-variable/inter` (the Inter font, **served
from our own origin** so the strict Content-Security-Policy `font-src 'self'` still holds; a font
CDN would have needed a CSP exception).

**No CSS framework.** Styles are four plain files in `src/styles/`: `tokens.css` (colours,
spacing scale, radii, shadows, type scale as CSS custom properties), `base.css` (reset, focus
ring, skip link, reduced motion), `layout.css` (the shell and its breakpoints) and
`components.css`. Components (`src/components/`) are small and ours: `AppShell`, `DataTable`,
`Drawer`/`Dialog`/`ConfirmDialog` (focus trap, Esc), toasts, `Combobox` pickers, `ImportDialog`,
`RunsChart` (an SVG bar chart), `GlobalSearch` (press `/`), status pills, stat cards. The owner's
visual direction: a dark navy sidebar grouped *Work / Business / Admin* with icons and live counts
(approvals, escalations), a light work area.

**Server state vs UI state.** Data that lives in the database (runs, approvals, invoices) is
*server state*. It belongs to TanStack Query, which caches it per query key, refetches it when
the window regains focus, and gives every view `isPending` / `isError` / `data`. Values that
exist only on the screen (the selected tab, a filter, a note typed into an approval card) are
*UI state* in `useState`. The record a drawer shows lives in the URL (`?open=INV-1006`,
`lib/useOpen.ts`), so search results, toasts and links on other pages open it directly.

## 15.3 Types generated from the API

`04` promised that the frontend's types would be generated, "so the two cannot drift silently".
Phase 8 earned that by adding Pydantic read models (`backend/app/schemas/views.py`) and
`response_model`s to every route the dashboard uses.

```ts
// frontend/src/api/types.ts
import type { components } from "./schema";      // generated by `make frontend-types`
type S = components["schemas"];
export type AuditRow = S["AuditRow"];             // has actor_name and record_label since Phase 11
```

Two checks keep the chain honest (`backend/tests/test_ui_contract.py`): the committed
`frontend/openapi.json` must equal the live document, and every path the frontend calls must
exist with that method. **It caught a Phase 11 slip:** the import dialog built its preview URL
from a variable (`${base}/preview`), which the contract scanner could not check; the paths are now
literal strings.

**Money is a string.** `"141600.10"` parsed as a JavaScript number becomes a binary float, and
sums drift. The read models serialise money as strings, and the UI only formats them with Indian
digit grouping (`₹1,41,600.00`, `lib/format.ts`), never parsing them for arithmetic that is
stored. (The quote builder's live total is a preview; the server computes the real one.)

## 15.4 The API client and the error model

`api/client.ts` adds the bearer token (kept in `sessionStorage`, gone when the tab closes), turns
an RFC 9457 problem body into an `ApiError` (status, `code`, detail, the response's
`X-Request-ID`, and `Retry-After` in seconds), and turns a non-JSON answer from a proxy into a
503-style error rather than a parse crash.

**One idempotency key per submission.** Phase 8 sent a fresh `Idempotency-Key` on every request,
so a person who clicked "Record payment", saw a timeout and clicked again could pay twice: the
second request had a new key. Phase 11's `useAction` (`components/forms.tsx`) keeps **one key per
submission**: the same key while the form's body is unchanged (a retry is recognised by the
backend and replayed, `04` §3), a new key once the user edits the form (it is a different request).

```ts
// components/forms.tsx (useSubmissionKey)
keyFor(body) {
  const json = JSON.stringify(body ?? {});
  if (!last.current || last.current.json !== json) last.current = { json, key: crypto.randomUUID() };
  return last.current.key;
}
```

**Retries: reads only.** `shouldRetry` retries a read at most three times, and only for a network
failure, a 429 or a 5xx; `retryDelay` waits `Retry-After` when the server sent one (capped at
30 s), otherwise backs off exponentially. **Writes are never retried automatically**; the person
sees the error and decides (with the same key, so a retry is safe).

**One error model** (`lib/errors.ts`, `describeError`) turns every failure into a title a person
understands, what to do, and the reference for support (code and request id):

| Status | The person sees |
|---|---|
| 0 (network) | "Can't reach the server": check the connection, or the server may be restarting |
| 400 | field errors next to the inputs (from the API's `errors` list) |
| 401 | "Please sign in again" (the token is dropped) |
| 403 | "You don't have access to this", or the 403 page for a whole screen |
| 404 | "Not found", or the 404 page for an unknown link |
| 409 | "This already exists" (duplicates) or "This changed in the meantime" |
| 422 | "Not allowed by policy" with the policy's reason |
| 429 | "Too many requests. Please wait N s" |
| 503 `OVERLOADED` | "FlowOps is busy right now. Try again in N s" |
| 503 `SERVICE_UNAVAILABLE`, 502, 504 | "FlowOps is restarting. Your data is safe" |
| 503 other | "A service FlowOps depends on is not responding" |
| 500 | "Something went wrong on our side", with the reference to send the administrator |

The server side of these answers (concurrency guard, pool and statement timeouts, Caddy's error
handling) is Chapter 13 and RUNBOOK §10. A render crash shows a recoverable page
(`ErrorBoundary`), and an offline banner appears when the browser loses the network.

## 15.5 Guided forms first

The owner's decision for gap P6 (2026-11-22): structured forms are the main way to work, free
text is secondary, and no language model is needed. Without a model, free text goes to the rule
parser (Config A), which only knows the demo catalog's keywords; a business with its own products
needs forms. So every step of the sale has one:

- **Tasks:** cards for "Open a support ticket", "Request a refund", "Record a payment", "Create a
  lead"; the free-text box sits below, labelled as the slower path.
- **Pickers instead of numbers.** `Combobox` searches as you type (`lib/pickers.ts`): customers by
  name, products by name or SKU (with price), orders, invoices, tickets. Nobody types `CUST-1004`
  from memory.
- **The pipeline lives where you look.** Lead drawer: *Score and qualify* → *Create opportunity*
  (the app then opens the new opportunity). Opportunity drawer: the quote builder with product
  lines and a live total. Quote drawer: *Issue to customer* → *Customer accepted* → *Open order*.
  Order drawer: *Generate invoice*. Invoice drawer: *Record payment*, pre-filled with the customer,
  the outstanding amount and the invoice number as memo; *Request a refund* only once something
  was paid.
- **Imports** (`ImportDialog`): download a template, choose a CSV, see a verdict for every row,
  then import all or nothing. A company that resembles an existing one ("Godavari Prints" vs
  "Godavari Print") is refused until the person ticks "these are different companies".

Each form submits one direct action: one tool call through the full ToolExecutor (permission,
validation, policy, idempotency, audit, verification, Chapter 10), recorded as a run with a
readable description ("qualify lead · Kaveri Textiles") and its business area.

## 15.6 The run timeline

The run detail (`views/RunTimeline.tsx`) explains what FlowOps did with a request, for a person
who is not reading code:

- the request (quoted), the outcome as a status, who handled it (rules, FlowOps, a form), and
  the result in a sentence;
- every **step** with a plain name ("Checked the request", "Understood the request", "Carried
  out the action", "Recorded the outcome"), its duration and up to six facts as chips, with
  empty values (`null`, `[]`) left out; the full raw data folds away under *Technical details*;
- every **tool execution** with the policy applied **in words** ("Refund auto-approve limit
  (v1)", the exact key and version on hover) and its error code in words;
- approvals with amounts, escalations with their queue.

**Amounts in policy text.** The policy engine writes reasons like `credit note 8000 exceeds the
limit 5000.00`. Changing those strings in the backend would change the text of benchmarked
systems after the held-out runs, so the backend is left alone and the dashboard formats them on
display (`moneyInText`: a bare number of three or more digits, or with paise, becomes rupees;
percentages, codes like `INV-1006` and dates are untouched). A unit test pins exactly those
cases.

Model output is rendered as **text only**: React escapes strings and the code never uses
`dangerouslySetInnerHTML`. A test feeds an explanation containing `<img src=x onerror=…>` and
checks that it appears as text and no `img` element exists.

## 15.7 Approvals in the UI

`ApprovalCard` (`views/Approvals.tsx`) shows what the approval is about in the words people use
("Credit note on INV-1006 · Sahyadri Pharma Pvt Ltd"), the amount large, the reason with rupee
amounts, who asked (name and avatar), the role that must decide, the policy in words, the expiry
and a link to the request. Approve or reject with an optional note; on success the card shows the
decision and the resumed run's new status. On failure it shows the API's message and **keeps the
buttons** (e.g. "you can't approve your own request"). The rules themselves (four eyes, payload
binding, single use, expiry) are enforced by the backend (Chapter 14 §14.4).

## 15.8 Sign-in and sessions

Email and password (`POST /auth/login`). The page asks the API which methods exist
(`GET /auth/config`) and shows the development sign-in only when the API says `dev_login: true`,
i.e. never in production. A user with a temporary password sees only "Choose a new password"
until they replace it. "Sign out" revokes every token of the user. Any 401 on a signed-in request
drops the token and returns to the sign-in page, saying the session ended.

**A restart must not look like a sign-out (Phase 11 bug).** On page load the dashboard checks the
session with `GET /me`. If the API was restarting, that call failed with a 503, the user stayed
unset, and the dashboard showed the **sign-in form** to someone whose session was still valid;
signing in again would have failed too. Now only a 401 means "signed out". A 503, 429 or network
error shows "FlowOps is restarting. You are still signed in", and the check repeats (honouring
`Retry-After`) until the API answers. Verified in a real browser through Caddy: the workspace came
back by itself 9.9 s after the API was started, with no page errors.

**A clock lesson (Phase 8).** The seed world is dated 2026-10-20, so the demo runs with
`FLOWOPS_FROZEN_NOW`, a dev/test-only setting that pins the business clock. Token lifetimes are
**security time** and always use the real clock; return windows and approval expiries use the
business clock. The Overview's date and its chart's last day come from the server's business day
(`business_today` in `/metrics/summary`), so the header matches the data.

## 15.9 Readable everywhere: names, numbers, formats

The owner's bar (2026-11-22) was a product a stakeholder would accept, so the review of every
screen looked for anything that read like a database:

- **Audit log:** the actor's name instead of "User #6"; the record's business number or name
  instead of an internal id ("INV-1006", "Kaveri Textiles"; an approval is named by what it
  approves, an import by its row count). `backend/app/api/labels.py` looks these up once per
  record type per page, so a page of 50 rows costs a handful of queries, not 50.
- **Tickets** show the company, not `CUST-1002`. **Form actions** in Activity describe themselves
  ("create lead · Kaveri Textiles") and carry their area (Sales, Support, Finance).
- **Formats:** dates and times in `en-IN`, Asia/Kolkata ("22 Nov 2026, 5:54 pm"), relative times
  with the exact time on hover; rupees with lakh grouping; status values as words in coloured
  pills, never colour alone.
- **Empty states** say what would appear and offer the action that creates it (an empty Catalog
  offers "Add product" and "Import a spreadsheet").

## 15.10 Phones and accessibility

The shell has three layouts (`styles/layout.css`): a full sidebar from 1200 px, an icon rail from
768 px, and below 768 px a top bar with a menu button that opens the navigation as a drawer.
Below 768 px the key tables become stacked cards (label and value per line) instead of
side-scrolling. Forms collapse to one column below 640 px.

Accessibility is built in rather than audited afterwards: a skip link, a visible focus ring on
every focusable element (`:focus-visible`), dialogs and drawers that trap focus and close on Esc,
ARIA roles for tabs, menus, comboboxes and the navigation, `role="status"` for toasts and loading,
`role="alert"` for errors, and `prefers-reduced-motion` honoured. `e2e/screens.spec.ts` runs
**axe** on the main screens and fails on any serious or critical finding; it found none.

## 15.11 How it was tested

| Check | What it proves | Where |
|---|---|---|
| Vitest: run timeline ×5 | steps, facts, policy names (raw key on hover), approval amounts, verified or the problems, model text never HTML | `src/test/RunTimeline.test.tsx` |
| Vitest: approvals ×3 | approve with note → resumed run; reject; a refusal keeps the buttons; idempotency key sent | `src/test/Approvals.test.tsx` |
| Vitest: client ×4, money ×5 | token; idempotency key only on writes; problem+json mapping; network errors; Indian grouping from strings | `src/test/client.test.tsx` |
| Vitest: sign-in ×7 | password sign-in; dev sign-in only when allowed; wrong password; forced change; mismatch never sent; 401 drops the token; **a restart keeps the session and recovers** | `src/test/Auth.test.tsx` |
| Vitest: escalations ×5 | resolve with outcome and note; acknowledge; queue rules; manager override; note replaces the buttons | `src/test/Escalations.test.tsx` |
| Vitest: formats ×3, errors ×3 | rupees, amounts inside policy text (and what must not change), policy and code names; every status's message; retry rules and `Retry-After` | `src/test/format.test.ts`, `errors.test.ts` |
| `tsc` strict + `vite build` | the whole app type-checks against the generated API types | `make frontend-check` |
| UI contract (pytest) | `openapi.json` is current; every path the frontend calls exists | `backend/tests/test_ui_contract.py` |
| **Playwright ×11** (CI, HTTPS) | password sign-in, wrong password refused; admin adds a user; audit chain verified; forced password change; navigation and the 403 page by role; a free-text run and its timeline; a guided form opens a ticket; an escalation resolved; sign-out; **no console errors or CSP violations** | `frontend/e2e/dashboard.spec.ts` |
| **Playwright ×6: the first sale** (CI, HTTPS, policies-only install) | admin imports a price list and a customer list and adds a rep and an analyst; the rep goes lead → qualify → opportunity → quote (₹74,000.00 from the imported price) → issue → accepted; the analyst invoices and records the payment (pre-filled ₹87,320.00); **the worker matches it and the invoice is paid** | `frontend/e2e/first-sale.spec.ts` |
| Playwright ×7 + axe (dev, demo data) | every screen on desktop and phone with realistic data; 0 serious/critical accessibility findings | `frontend/e2e/screens.spec.ts`, `docs/screenshots/` |

## 15.12 What the Phase 11 checks found

Each of these was found by looking at real screens or by a test, not by reading the code:

1. **The lead drawer closed after "Score and qualify"**, hiding the obvious next step; the
   fresh-install test could not find "Create opportunity". It now stays open on the scored lead.
2. **A restart showed the sign-in form** to signed-in users (§15.8).
3. **A retried payment could be recorded twice**: a new idempotency key per request (§15.4).
4. **The audit log read like a database dump**: "User #6", "Lead 5", raw UUIDs (§15.9).
5. **The invoice drawer offered "Request a refund" on an unpaid invoice** and no way to record the
   payment; now the actions follow the invoice's state and the user's permissions.
6. **"All 1 rows are ready to import"**: singular wording.
7. **A false pass in our own test.** The first "invoice is paid" assertion looked for the word
   "Paid", which the drawer's progress label ("Paid ₹0.00 of ₹87,320.00") always shows; the
   test passed while the invoice was still *Issued*. It now checks that the paid amount equals
   the total and that the list's status cell says Paid. A test must check the thing, not a word
   that happens to be near it.

## 15.13 Phase 12-13 screens: payouts, reset, System health, MFA, erasure, imports

**Status: Implemented · Tested** (Vitest for the reset pages; the payout and reset flows in CI's
fresh-install browser test on the production stack). Screenshots were not yet retaken for this
edition.

**Finance > Refunds in manual payout mode** (`views/Finance.tsx`). A refund waiting for the bank
shows the pill **Payout due**, and a "Payout due" filter and a sidebar count find them. The
refund drawer shows what finance needs to make the transfer: the amount, the customer, the invoice
and *how the customer paid* (the allocated payments' method and reference, so finance can find the
account). **Record payout** takes the UTR, method and payment date; the amount is fixed to the
refund amount. A confirmation dialog repeats the UTR and amount and says what will happen ("marks
the refund paid, issues the credit note, closes the ticket"), because this is the one screen where
a typo means money paid to the wrong record. Finance managers get **Correct reference**, which
asks for a reason. The Overview's "Waiting for you" shows **Payouts to make** to finance and
support roles, and a run that ended at "awaiting payout" says so in words on its timeline.

**Forgot / reset password** (`views/PasswordReset.tsx`). Both pages are public and reuse the
sign-in frame. The request page shows the server's single answer ("If an active account uses that
email, a link … is on its way"), whatever the email, and suggests checking spam or asking an
administrator. The reset page reads the token from the link; with no token it says the link is
incomplete; it checks the two passwords match before sending, shows the server's policy errors on
the field, and after success offers "Sign in". `App.tsx` routes `/reset-password` **before** the
session check, so the emailed link works even in a browser where someone else is signed in.

**Admin > System health** (`views/System.tsx`, admins only, refreshes every 30 s). One row per
check from §13.13, green "OK" or red "Problem" with the sentence that says what to do and "failing
since …"; a side card with the version, payout mode, email server, whether the webhook and
healthchecks.io are configured, the last backup and when the worker was last seen; and a list of
emails that could not be delivered, with the error. The page and the worker use the same
`run_checks`, so what the page shows is what the alerts are based on.

**Two-step sign-in (Phase 13)** (`views/Mfa.tsx`). After the password, the sign-in page shows a
second step for the 6-digit code (numeric keyboard, `autocomplete="one-time-code"`, spaces
ignored) with "Lost your phone? Use a recovery code". Approvers and admins without MFA see the
set-up instead of the workspace: install an app, **Start set-up**, scan the QR code (or type the
key shown in groups of four), confirm one code, then the ten recovery codes with Copy and
Download and an "I have saved these codes" check before **Continue**. The QR code is drawn as SVG
`<rect>`/`<path>` elements from the module grid of `qrcode-generator` (2.0.4, no dependencies),
not injected markup, so the strict Content-Security-Policy (no inline styles) holds; the library
loads only on this screen (a 21 kB chunk). The Account page is now "Password and sign-in" with an
MFA card (status, new recovery codes, turn off where the role allows); Users shows "Two-step on" /
"not set up" and **Reset two-step** with a confirmation.

**Erasure and opening balances (Phase 13).** On a company page, admins see **Erase personal data**
beside each contact: a dialog explains what is replaced and what is kept, asks for a reason and
the contact's name typed (case and spacing ignored) and stays disabled until both are there; an
erased contact shows an "Erased" pill. Finance › Invoices has **Import open invoices** for
finance managers and admins (the shared import dialog: template, preview with each row's problems,
the rupees to collect), an "Opening balance" pill in the list, and a drawer that says refunds and
credit notes for it belong in the accounting software. System health gained rows for off-site
copies and the nightly clean-up.

**Bundle size.** The MFA screens and the QR library pushed the main bundle over Vite's 500 kB
warning (518 kB). Loading the QR code on demand brought it to 498 kB; lazy-loading the admin pages
(Users, System health, Audit log, Benchmark), which most people never open, brought it to 387 kB.

## 15.14 Common mistakes

- Putting business rules in the frontend ("hide the approve button above ₹10,000"). Hiding is a
  convenience; only the server decides.
- Hand-writing API types; building API paths from variables the contract test cannot see.
- Parsing money into a JavaScript number.
- Copying server data into `useState`, which goes stale; let the query cache own it.
- A new idempotency key on every retry (the retry is then a second payment).
- Retrying writes automatically.
- Treating every failed session check as "signed out".
- Showing "Something went wrong" instead of what happened, what to do, and a reference.
- Rendering model output with `dangerouslySetInnerHTML`.
- Loading fonts from a CDN under a strict CSP (or weakening the CSP to allow it).
- Judging a UI by its tests alone; look at screenshots with realistic data.

## 15.15 Interview questions for this chapter

1. *How do you keep a TypeScript frontend in sync with a Python API?* Generate the types from the
   API's OpenAPI document, commit them, and fail a test when the committed schema is stale or the
   frontend calls a path that does not exist. That needs typed response models, and literal paths.
2. *How does your UI prevent a double payment?* One idempotency key per submission, reused if the
   user retries the same form, new once they change it; the backend replays the stored result
   for a repeated key. Writes are never retried automatically.
3. *What does the user see when the server is overloaded or restarting?* A fast typed answer
   (503 with `Retry-After`) turned into "busy, try again in 5 s" or "restarting, your data is
   safe"; reads retry by themselves; a signed-in user stays signed in.
4. *Why guided forms when you have an LLM?* Without a model, free text only works for the
   vocabulary the rules know; forms with pickers always work, can't be misunderstood, and are
   faster for routine work. Free text stays for the unusual request.
5. *Why send money as strings?* JSON numbers become binary floats in JavaScript; strings keep the
   exact decimal, and the UI only formats them.
6. *Where are approvals enforced?* In the API: role, four eyes, payload binding, single use and
   expiry. The UI filters the queue by role and shows the API's refusal.
7. *How do you render LLM-generated text safely in React?* As text; never
   `dangerouslySetInnerHTML`; test it with an HTML payload.
8. *How did you make the audit log readable without slowing it down?* Look up labels once per
   record type per page (a batch `IN` query), not per row.
9. *How do you test accessibility?* Build it in (focus, roles, keyboard, reduced motion), then run
   axe in real-browser tests and fail on serious findings.
10. *Tell me about a bug your own test hid.* The "invoice paid" assertion matched a label, not the
    status; it passed while the invoice was unpaid. Assert on the value that proves the outcome.
