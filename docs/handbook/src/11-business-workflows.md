# 11. Business Workflow Implementation

> **Chapter status: written in Phase 3, which is next.** The workflow *services*, the executor
> and the event handlers do not exist yet. What exists is the data model each workflow will act
> on, with the database-level rules it cannot break (**Implemented · Tested**), the seed world it
> will be exercised against, and the designed state machines (**Planned**). This page records
> that foundation. Phase 3 replaces it with the full chapter: initial state, request, decision
> process, tools invoked, validations, approval conditions and final database state for every
> workflow, traced through real runs and tests.

## 11.1 What each department's workflow can already rely on

| Workflow | Rules already enforced by the database (Implemented · Tested) |
|---|---|
| **Sales** | One open lead per company + product (`uq_leads_open_company_product`); a lead converts to at most one opportunity; one live quote per opportunity; quote arithmetic (`total = subtotal − discount + tax`, `discount ≤ subtotal`, `discount_pct` 0–100); a quote is accepted into at most one order; standard orders have a positive total and no parent |
| **Support** | Ticket descriptions ≤ 5,000 characters; resolved/closed tickets carry a resolution type and time; one replacement order per ticket; replacements are zero-value and reference parent order and ticket; one live refund per ticket |
| **Finance** | One invoice per order; invoice status consistent with amounts; refunds ≤ paid; net paid + credits ≤ total; payment allocation within the payment amount and consistent with payment status; unique bank `payment_reference`; one credit note per refund; processed refunds carry a gateway reference |
| **Approvals** | Four-eyes rule (`decided_by ≠ requested_by`); decided approvals carry decider and time; one pending approval per action + entity + payload hash; payload hash is a SHA-256 digest |

The policy values the workflows will read are seeded as version 1 of 14 keys
(`config/policies.yaml`). Among them: minimum lead qualification score 60, discount auto-approve
up to 10 %, discount hard cap 25 %, quote validity 30 days, GST 18 %, return window 30 days from
delivery, cumulative refund auto-approve limit ₹10,000 per invoice, high-value order threshold
₹1,00,000, credit-note auto-approve limit ₹5,000, duplicate-payment window 7 days, payment match
tolerance ₹1.00, approval expiry 72 hours.

## 11.2 The seed world as a test bed

`base_world_v1` was designed so every workflow branch has data to act on: a paid and reconciled
invoice inside the return window (`INV-1001`), an unpaid delivered order (the credit-note path,
`INV-1002`), a paid order outside the window (`INV-1003`), a partially paid invoice (`INV-1004`),
an unpaid invoice with an unmatched payment waiting (`INV-1006` / `SBI-NEFT-77410`), an overdue
invoice for a customer on credit hold (`INV-1007` / `CUST-1003`), two look-alike companies for
disambiguation ("ABC Technologies Pvt Ltd" and "ABC Foods"), an open lead, an approved quote, and
an inactive user.

## 11.3 Designed state machines (Planned)

The allowed *values* of every status are enforced today. The allowed *moves* will be enforced in
Phase 3 by one transition table per entity. The designs, from `03`:

![Figure 11.1](diagram:03-state-machines-03)

*Figure 11.1 — Lead lifecycle (design).*

![Figure 11.2](diagram:03-state-machines-05)

*Figure 11.2 — Quote lifecycle, including discount approval (design).*

![Figure 11.3](diagram:03-state-machines-07)

*Figure 11.3 — Support ticket lifecycle (design).*

![Figure 11.4](diagram:03-state-machines-11)

*Figure 11.4 — Refund request lifecycle (design).*

The order, invoice (two independent dimensions: payment status and reconciliation status),
payment, approval and outbox-event machines are in Appendix A (`03` §3).

## 11.4 What this chapter will contain after Phase 3

- **Sales**: lead management with exact and fuzzy (trigram) duplicate detection, qualification
  scoring, opportunities, quotes with catalog prices and GST, discounts and their approval rule,
  acceptance into an order, and the `order.created` hand-off to Finance.
- **Customer Support**: ticket creation, classification and priority rules, customer and order
  resolution (including the multiple-candidate case), eligibility, replacement / refund / credit
  note / escalation, resolution and verification.
- **Finance**: invoice generation from the outbox event, payment recording, deterministic
  matching (allocate, or flag for ambiguity or suspected duplicates), reconciliation, refunds with
  approval and the simulated gateway, credit notes, and the global consistency invariants.
- **Cross-department workflows**: end-to-end sequence diagrams (quote → order → invoice →
  payment → refund), failure handling across boundaries, compensation (`03` §4).
- The ten required Phase 3 tests (`08`), each linked to the behaviour it proves.
