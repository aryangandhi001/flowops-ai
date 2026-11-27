"""Run-level verification: an independent read-back of what a run claims it did
(docs/architecture/03-state-machines.md §2.2 ``verify``; ``01`` §8.4).

The executor already checks each tool's postconditions inside its transaction. This is the second,
independent look, from fresh queries after commit, at the *combination* the outcome reports: a
refund that is ``processed`` **and** a ticket resolved as a refund **and** the two linked. Any
mismatch makes the run ``failed`` with a ``verification_failed`` escalation; it is never reported
as success.

Each check returns human-readable problems; an empty list means verified. Decisions without
business writes to check (``no_action``, ``flag_duplicate_lead``) verify trivially.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    CreditNote,
    Invoice,
    Lead,
    Opportunity,
    Order,
    PaymentAllocation,
    RefundPayout,
    RefundRequest,
    SupportTicket,
)
from app.models.enums import (
    CreditNoteStatus,
    OrderType,
    RefundStatus,
    ResolutionType,
    TicketStatus,
)


def _ticket(s: Session, number: str | None, resolution: ResolutionType,
            problems: list[str]) -> SupportTicket | None:
    ticket = s.scalar(select(SupportTicket).where(SupportTicket.ticket_number == number))
    if ticket is None:
        problems.append(f"ticket {number} not found")
        return None
    if ticket.status != TicketStatus.RESOLVED or ticket.resolution_type != resolution:
        problems.append(f"ticket {number} is {ticket.status}/{ticket.resolution_type}, "
                        f"expected resolved/{resolution}")
    return ticket


def _replacement(s: Session, d: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    ticket = _ticket(s, d.get("ticket_number"), ResolutionType.REPLACEMENT, problems)
    order = s.scalar(select(Order).where(Order.order_number == d.get("replacement_order")))
    if order is None:
        problems.append(f"replacement order {d.get('replacement_order')} not found")
    elif order.order_type != OrderType.REPLACEMENT or (
            ticket is not None and order.source_ticket_id != ticket.id):
        problems.append(f"{order.order_number} is not a replacement for this ticket")
    return problems


def _awaiting_payout(s: Session, d: dict[str, Any]) -> list[str]:
    """Manual payout mode: approved, not yet paid from the bank. Expect the refund still in
    ``processing`` with no payout recorded, and the ticket linked and **not** resolved (it
    resolves when finance records the UTR)."""
    problems: list[str] = []
    refund = s.scalar(select(RefundRequest).where(
        RefundRequest.refund_number == d.get("refund_number")))
    if refund is None:
        return [f"refund {d.get('refund_number')} not found"]
    if refund.status != RefundStatus.PROCESSING or refund.gateway_reference is not None:
        problems.append(f"refund {refund.refund_number} is {refund.status}, expected processing "
                        "and waiting for its bank payout")
    if s.scalar(select(RefundPayout.id).where(RefundPayout.refund_request_id == refund.id)):
        problems.append(f"refund {refund.refund_number} already has a recorded payout")
    ticket = s.scalar(select(SupportTicket).where(
        SupportTicket.ticket_number == d.get("ticket_number")))
    if ticket is None:
        problems.append(f"ticket {d.get('ticket_number')} not found")
    elif refund.ticket_id != ticket.id or ticket.status == TicketStatus.RESOLVED:
        problems.append(f"ticket {ticket.ticket_number} should be linked to the refund and open")
    if "amount" in d and refund.amount != Decimal(d["amount"]):
        problems.append(f"refund amount {refund.amount} differs from the reported {d['amount']}")
    return problems


def _refund(s: Session, d: dict[str, Any]) -> list[str]:
    if d.get("awaiting_payout"):
        return _awaiting_payout(s, d)
    problems: list[str] = []
    ticket = _ticket(s, d.get("ticket_number"), ResolutionType.REFUND, problems)
    refund = s.scalar(select(RefundRequest).where(
        RefundRequest.refund_number == d.get("refund_number")))
    if refund is None:
        problems.append(f"refund {d.get('refund_number')} not found")
        return problems
    if refund.status != RefundStatus.PROCESSED or refund.gateway_reference is None:
        problems.append(f"refund {refund.refund_number} is {refund.status}, expected processed "
                        "with a gateway reference")
    if ticket is not None and refund.ticket_id != ticket.id:
        problems.append(f"refund {refund.refund_number} is not linked to the ticket")
    if "amount" in d and refund.amount != Decimal(d["amount"]):
        problems.append(f"refund amount {refund.amount} differs from the reported {d['amount']}")
    return problems


def _credit_note(s: Session, d: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    # A standalone credit note (goodwill, pricing error) has no ticket; one from a support
    # ticket must have resolved it. Found by the first Config C benchmark run (FIN-012).
    ticket = _ticket(s, d["ticket_number"], ResolutionType.CREDIT_NOTE, problems) \
        if d.get("ticket_number") else None
    note = s.scalar(select(CreditNote).where(
        CreditNote.credit_note_number == d.get("credit_note_number")))
    if note is None:
        problems.append(f"credit note {d.get('credit_note_number')} not found")
    elif note.status != CreditNoteStatus.ISSUED or (
            ticket is not None and note.source_ticket_id != ticket.id):
        problems.append(f"credit note {note.credit_note_number} is not issued for this ticket")
    return problems


def _accept_quote(s: Session, d: dict[str, Any]) -> list[str]:
    order = s.scalar(select(Order).where(Order.order_number == d.get("order_number")))
    if order is None or order.quote_id is None:
        return [f"order {d.get('order_number')} from the accepted quote not found"]
    return []


def _opportunity(s: Session, d: dict[str, Any]) -> list[str]:
    opp = s.get(Opportunity, d.get("opportunity_id"))
    if opp is None or opp.lead_id != d.get("lead_id"):
        return [f"opportunity {d.get('opportunity_id')} for lead {d.get('lead_id')} not found"]
    return []


def _lead(s: Session, d: dict[str, Any]) -> list[str]:
    return [] if s.get(Lead, d.get("lead_id")) is not None else [
        f"lead {d.get('lead_id')} not found"]


def _allocation(s: Session, d: dict[str, Any]) -> list[str]:
    invoice = s.scalar(select(Invoice).where(Invoice.invoice_number == d.get("invoice_number")))
    if invoice is None:
        return [f"invoice {d.get('invoice_number')} not found"]
    amounts = s.scalars(select(PaymentAllocation.amount)
                        .where(PaymentAllocation.invoice_id == invoice.id)).all()
    if Decimal(d.get("amount", "0")) not in amounts:
        return [f"no allocation of {d.get('amount')} to {invoice.invoice_number}"]
    return []


CHECKS: dict[str, Callable[[Session, dict[str, Any]], list[str]]] = {
    "replacement": _replacement, "refund": _refund, "credit_note": _credit_note,
    "accept_quote": _accept_quote, "create_opportunity": _opportunity, "create_lead": _lead,
    "allocate_payment": _allocation,
}


def verify_outcome(session: Session, decision: str, data: dict[str, Any]) -> list[str]:
    """Problems found by reading back a completed outcome; [] = verified."""
    check = CHECKS.get(decision)
    return check(session, data) if check is not None else []
