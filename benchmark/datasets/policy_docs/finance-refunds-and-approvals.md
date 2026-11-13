---
slug: finance-refunds-and-approvals
version: 1
title: Refund processing and approval limits
domain: finance
trust_level: reviewed_internal
---
# Refund processing and approval limits

## Refund lifecycle
A refund request moves through requested, pending approval (when needed), approved, processing
and processed. A refund that is rejected or whose approval expires is closed as rejected and the
support ticket returns to the agent.

## Approval limit
Refunds up to ₹10,000.00 per invoice are approved automatically. Above that, a finance manager
must approve before any money moves. The limit is cumulative per invoice: splitting one refund
into several smaller requests does not avoid approval, because earlier refunds on the same
invoice count towards the limit.

## Who can approve
Only a finance manager may approve a refund, and never the person who requested it (the
four-eyes rule). An approval is tied to the exact refund and amount it was granted for; it
cannot be reused for a different amount or a second payout. Pending approvals expire after
72 hours.

## Refundable balance
The total refunded on an invoice can never exceed what the customer actually paid on it, minus
earlier refunds. A refund is refused if the invoice has not been paid.

## Paying out and failures
The payout is sent to the payment gateway with a unique key per refund. If the gateway does not
answer, the refund stays in processing and the payout is retried with the same key, so the
customer is never paid twice. A reconciliation job completes refunds that stayed in processing
for more than a few minutes.
