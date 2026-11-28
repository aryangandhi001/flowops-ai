"""Payments: recording, deterministic matching, allocation (03-state-machines.md §3.6).

Allocation is the one place where two transactions can race on the same money: two payments
settling one invoice, or one payment split across invoices. Rows are locked with
``SELECT … FOR UPDATE`` in a fixed order (payment first, then invoice) so concurrent allocations
serialize instead of both reading the old ``amount_paid``, and cannot deadlock on each other. The
invoice CHECKs (``settlement_le_total``, ``status_matches_amounts``) and the payment CHECK
(``allocated_within_amount``) refuse anything that slips through.

The memo on a payment is customer-authored, untrusted text. The matcher only extracts invoice
numbers from it with a regular expression and then requires the invoice to belong to the payer.
"""

import datetime as dt
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailedError
from app.core.money import money
from app.models import Customer, Invoice, Payment, PaymentAllocation
from app.models.enums import InvoiceStatus, PaymentMethod, PaymentStatus
from app.policies import engine as pe
from app.services.finance.states import (
    INVOICE_PAYMENT,
    PAYMENT,
    derive_invoice_status,
    outstanding,
)

_MEMO_INVOICE = re.compile(r"\binv(?:oice)?[\s\-#:]*(\d{4,9})\b", re.IGNORECASE)
OPEN_INVOICE = (InvoiceStatus.ISSUED, InvoiceStatus.PARTIALLY_PAID)


def _memo_tokens(memo: str | None) -> set[str]:
    """Words of a memo, for spotting an opening balance's external number (e.g. "TLY/2026/0412"
    in "part payment against TLY/2026/0412")."""
    return {t.strip(".,;:()[]").lower() for t in (memo or "").split() if t.strip(".,;:()[]")}


def payment_by_reference(session: Session, reference: str, *, lock: bool = False) -> Payment:
    query = select(Payment).where(Payment.payment_reference == reference)
    payment = session.scalar(
        query.with_for_update().execution_options(populate_existing=True)
        if lock else query)
    if payment is None:
        raise NotFoundError(f"payment {reference} not found")
    return payment


def customer_by_number(session: Session, number: str) -> Customer:
    customer = session.scalar(select(Customer).where(Customer.customer_number == number))
    if customer is None:
        raise NotFoundError(f"customer {number} not found")
    return customer


def invoice_outstanding(invoice: Invoice) -> Decimal:
    return outstanding(total=invoice.total_amount, paid=invoice.amount_paid,
                       refunded=invoice.amount_refunded, credited=invoice.amount_credited)


def record(session: Session, *, reference: str, customer: Customer | None, amount: Decimal,
           received_at: dt.datetime, payer_name: str, memo: str | None,
           method: PaymentMethod) -> Payment:
    payment = Payment(payment_reference=reference, customer_id=customer.id if customer else None,
                      amount=money(amount), received_at=received_at, payer_name=payer_name,
                      memo=memo, method=method, status=PaymentStatus.UNMATCHED)
    session.add(payment)
    session.flush()
    return payment


def allocate(session: Session, *, payment: Payment, invoice: Invoice, amount: Decimal,
             tool_execution_id: int | None = None) -> PaymentAllocation:
    """Apply ``amount`` of ``payment`` to ``invoice``. Caller must hold both row locks."""
    amount = money(amount)
    if amount <= 0:
        raise ValidationFailedError("allocation must be positive")
    if invoice.status not in OPEN_INVOICE:
        raise ValidationFailedError(f"invoice {invoice.invoice_number} is {invoice.status}")
    if payment.customer_id is not None and payment.customer_id != invoice.customer_id:
        raise ValidationFailedError("payment and invoice belong to different customers")
    unallocated = payment.amount - payment.allocated_amount
    if amount > unallocated:
        raise ValidationFailedError(f"only {unallocated} of the payment is unallocated")
    already = session.scalar(select(PaymentAllocation.id).where(
        PaymentAllocation.payment_id == payment.id, PaymentAllocation.invoice_id == invoice.id))
    if already is not None:
        # Allocations are immutable links, one per (payment, invoice): a top-up would need a
        # correction flow, not a second row.
        raise ValidationFailedError("this payment is already allocated to this invoice")
    due = invoice_outstanding(invoice)
    if amount > due:
        raise ValidationFailedError(f"invoice {invoice.invoice_number} has only {due} outstanding")

    allocation = PaymentAllocation(payment_id=payment.id, invoice_id=invoice.id, amount=amount,
                                   tool_execution_id=tool_execution_id)
    session.add(allocation)
    payment.allocated_amount = money(payment.allocated_amount + amount)
    target = (PaymentStatus.ALLOCATED if payment.allocated_amount == payment.amount
              else PaymentStatus.PARTIALLY_ALLOCATED)
    if target != payment.status:          # a second partial allocation keeps the status
        PAYMENT.apply(payment, target)
    invoice.amount_paid = money(invoice.amount_paid + amount)
    new_status = derive_invoice_status(total=invoice.total_amount, paid=invoice.amount_paid,
                                       refunded=invoice.amount_refunded,
                                       credited=invoice.amount_credited)
    if new_status != invoice.status:
        INVOICE_PAYMENT.apply(invoice, new_status)
    session.flush()
    return allocation


def flag(payment: Payment, status: Literal["flagged_duplicate", "needs_review"]) -> None:
    PAYMENT.apply(payment, PaymentStatus(status))


@dataclass(frozen=True)
class MatchDecision:
    action: Literal["allocate", "flag_duplicate", "review"]
    reason: str
    invoice_number: str | None = None
    amount: Decimal | None = None
    duplicate_of: str | None = None


def auto_match(session: Session, payment: Payment, policies: pe.PolicySet) -> MatchDecision:
    """Deterministic matching. Only unambiguous cases allocate; everything else goes to a human."""
    if payment.customer_id is None:
        return MatchDecision("review", "payer is not a known customer")

    window = dt.timedelta(days=policies.get("finance.duplicate_payment_window_days"))
    twin = session.scalar(select(Payment).where(
        Payment.id != payment.id, Payment.customer_id == payment.customer_id,
        Payment.amount == payment.amount,
        Payment.received_at.between(payment.received_at - window, payment.received_at + window))
        .order_by(Payment.received_at))
    if twin is not None:
        return MatchDecision("flag_duplicate",
                             f"same amount from the same customer within {window.days} days",
                             duplicate_of=twin.payment_reference)

    open_invoices = session.scalars(select(Invoice).where(
        Invoice.customer_id == payment.customer_id, Invoice.status.in_(OPEN_INVOICE))
        .order_by(Invoice.issue_date)).all()
    unallocated = payment.amount - payment.allocated_amount

    mentioned = {f"INV-{n}" for n in _MEMO_INVOICE.findall(payment.memo or "")}
    memo_tokens = _memo_tokens(payment.memo)
    external = [i for i in open_invoices
                if i.external_number and i.external_number.lower() in memo_tokens]
    if mentioned or external:
        named = [i for i in open_invoices if i.invoice_number in mentioned] or external
        if len(named) == 1:
            invoice = named[0]
            return MatchDecision("allocate", "invoice named in the memo",
                                 invoice.invoice_number, min(unallocated,
                                                             invoice_outstanding(invoice)))
        return MatchDecision("review", "memo names an invoice that is not open for this payer"
                             if not named else "memo names several open invoices")

    exact = [i for i in open_invoices if pe.payment_amounts_match(
        policies, payment=unallocated, outstanding=invoice_outstanding(i))]
    if len(exact) == 1:
        invoice = exact[0]
        return MatchDecision("allocate", "amount matches exactly one open invoice",
                             invoice.invoice_number, min(unallocated, invoice_outstanding(invoice)))
    return MatchDecision("review", "no unique invoice matches the amount" if not exact
                         else "several open invoices match the amount")
