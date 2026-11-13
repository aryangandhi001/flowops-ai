---
slug: finance-payments-and-matching
version: 1
title: Recording payments and matching them to invoices
domain: finance
trust_level: reviewed_internal
---
# Recording payments and matching them to invoices

## Recording a payment
Every incoming bank transfer (NEFT, IMPS, RTGS or UPI) is recorded once, under its bank
reference. A second payment with the same reference is refused, because it is the same money.

## Automatic matching
After a payment is recorded the system tries to apply it to an invoice:
1. If the memo names an invoice of the same customer that is still open, apply it there.
2. Otherwise, if the amount equals exactly one open invoice of that customer, within ₹1.00,
   apply it there.
3. Otherwise leave the payment unallocated for a finance analyst to review.

## Suspected duplicate payments
If the same customer pays the same amount again within 7 days, the payment is flagged as a
suspected duplicate and not applied until an analyst confirms it. Customers sometimes pay twice
by mistake; applying the second payment would hide the error.

## Partial payments and overpayments
A payment smaller than the invoice leaves it partially paid. A payment can never be applied
beyond what an invoice still owes; any remainder stays on the payment as unallocated credit.

## Reconciliation
An invoice is reconciled when the amount recorded as paid equals the sum of payments applied to
it, and every applied payment is in good standing. Reconciliation never changes amounts; when
the numbers disagree the invoice is marked for review with the reasons.
