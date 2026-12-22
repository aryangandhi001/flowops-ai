"""Refund domain logic (docs/architecture/03-state-machines.md §3.7; 01-architecture.md §8.3).

A refund moves through three transactions so that the external payout is never ambiguous:

1. ``process_refund``  requested/pending_approval -> approved -> processing   (commit)
2. gateway payout with idempotency key ``payout:{refund_number}``          (the gateway's own txn)
3. ``settle_refund``   processing -> processed; paired credit note; invoice amounts (commit)

If the process dies between 2 and 3, the refund stays ``processing`` ("we may have paid"). Calling
``settle_refund`` again re-calls the gateway with the same key, gets the original payout back and
completes step 3. Nothing is paid twice.

Functions here run inside the executor's transaction and never commit.
"""

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailedError
from app.core.money import money
from app.models import CreditNote, Invoice, Order, RefundRequest, SupportTicket
from app.models.enums import InvoiceKind, RefundStatus, TicketStatus
from app.services.finance.states import INVOICE_PAYMENT, REFUND, derive_invoice_status
from app.services.support.states import TICKET

F = RefundStatus
# Requested but not yet paid out: these reserve part of the refundable balance.
OPEN_REFUND = (F.REQUESTED, F.PENDING_APPROVAL, F.APPROVED, F.PROCESSING)


def invoice_by_number(session: Session, number: str, *, lock: bool = False) -> Invoice:
    query = select(Invoice).where(Invoice.invoice_number == number)
    invoice = session.scalar(
        query.with_for_update().execution_options(populate_existing=True)
        if lock else query)
    if invoice is None:
        raise NotFoundError(f"invoice {number} not found")
    return invoice


def refund_by_number(session: Session, number: str, *, lock: bool = False) -> RefundRequest:
    query = select(RefundRequest).where(RefundRequest.refund_number == number)
    refund = session.scalar(
        query.with_for_update().execution_options(populate_existing=True)
        if lock else query)
    if refund is None:
        raise NotFoundError(f"refund {number} not found")
    return refund


def ticket_by_number(session: Session, number: str) -> SupportTicket:
    ticket = session.scalar(select(SupportTicket).where(SupportTicket.ticket_number == number))
    if ticket is None:
        raise NotFoundError(f"ticket {number} not found")
    return ticket


def _sum_refunds(session: Session, invoice_id: int, statuses: tuple[RefundStatus, ...],
                 exclude_id: int | None = None) -> Decimal:
    query = select(func.coalesce(func.sum(RefundRequest.amount), 0)).where(
        RefundRequest.invoice_id == invoice_id, RefundRequest.status.in_(statuses))
    if exclude_id is not None:
        query = query.where(RefundRequest.id != exclude_id)
    return money(session.scalars(query).one())    # an aggregate always returns one row


def refundable_balance(session: Session, invoice: Invoice) -> Decimal:
    """Net cash received minus refunds already requested and not yet paid out."""
    reserved = _sum_refunds(session, invoice.id, OPEN_REFUND)
    return money(invoice.amount_paid - invoice.amount_refunded - reserved)


def cumulative_refunds(session: Session, refund: RefundRequest) -> Decimal:
    """Refunds on the invoice that are paid out or committed to, including this one. Used for the
    approval limit, so a large refund split into small ones is still caught."""
    invoice = session.get(Invoice, refund.invoice_id)
    assert invoice is not None
    committed = _sum_refunds(session, invoice.id, (F.APPROVED, F.PROCESSING), exclude_id=refund.id)
    return money(invoice.amount_refunded + committed + refund.amount)


def order_of(session: Session, invoice: Invoice) -> Order:
    order = session.get(Order, invoice.order_id)
    assert order is not None
    return order


def create_request(session: Session, *, invoice: Invoice, ticket: SupportTicket | None,
                   amount: Decimal, reason_code: str, requested_by: int) -> RefundRequest:
    # An invariant, not a policy: no refund larger than the cash still refundable. The policy
    # check refuses this first in configs A and C; Config B's reduced executor has no policy
    # engine, and without this check its refund would be paid out before the invoice CHECK
    # refused the bookkeeping (Phase 7 guard sweep).
    if invoice.kind == InvoiceKind.OPENING_BALANCE:
        raise ValidationFailedError(
            f"{invoice.invoice_number} is an opening balance from the accounting software; "
            "refunds for it are handled there")
    rest = refundable_balance(session, invoice)
    if amount <= 0 or amount > rest:
        raise ValidationFailedError(
            f"refund {money(amount)} exceeds the refundable balance {rest} on "
            f"{invoice.invoice_number}",
            extra={"invoice_number": invoice.invoice_number, "refundable": str(rest)})
    refund = RefundRequest(invoice_id=invoice.id, ticket_id=ticket.id if ticket else None,
                           amount=money(amount), reason_code=reason_code,
                           requested_by=requested_by, status=F.REQUESTED)
    session.add(refund)
    session.flush()
    session.refresh(refund, ["refund_number"])
    return refund


def mark_pending_approval(session: Session, refund: RefundRequest) -> None:
    if refund.status == F.REQUESTED:
        REFUND.apply(refund, F.PENDING_APPROVAL)
    if refund.ticket_id is not None:
        ticket = session.get(SupportTicket, refund.ticket_id)
        if ticket is not None and ticket.status == TicketStatus.IN_PROGRESS:
            TICKET.apply(ticket, TicketStatus.PENDING_APPROVAL)


def start_processing(refund: RefundRequest) -> None:
    """Steps to ``processing``. Called only after policy (and, if required, an approval) passed."""
    if refund.status in (F.REQUESTED, F.PENDING_APPROVAL):
        REFUND.apply(refund, F.APPROVED)
    REFUND.apply(refund, F.PROCESSING)


def settle(session: Session, *, refund: RefundRequest, gateway_reference: str, now: object,
           created_by: int) -> CreditNote:
    """Record a confirmed payout: refund processed, paired credit note, invoice amounts."""
    REFUND.apply(refund, F.PROCESSED)
    refund.gateway_reference = gateway_reference
    refund.processed_at = now  # type: ignore[assignment]
    invoice = session.get(Invoice, refund.invoice_id, with_for_update=True,
                          populate_existing=True)
    assert invoice is not None
    invoice.amount_refunded = money(invoice.amount_refunded + refund.amount)
    # The paired credit note keeps the invoice settled: refunded cash is credited, not re-owed.
    invoice.amount_credited = money(invoice.amount_credited + refund.amount)
    new_status = derive_invoice_status(total=invoice.total_amount, paid=invoice.amount_paid,
                                       refunded=invoice.amount_refunded,
                                       credited=invoice.amount_credited)
    if new_status != invoice.status:
        INVOICE_PAYMENT.apply(invoice, new_status)
    note = CreditNote(invoice_id=invoice.id, refund_request_id=refund.id,
                      source_ticket_id=refund.ticket_id,
                      approval_request_id=refund.approval_request_id, amount=refund.amount,
                      reason_code="refund", reason_text=f"Paired with {refund.refund_number}",
                      created_by=created_by)
    session.add(note)
    session.flush()
    session.refresh(note, ["credit_note_number"])
    return note


def fail(refund: RefundRequest, reason: str) -> None:
    REFUND.apply(refund, F.FAILED)
    refund.failure_reason = reason[:500]
