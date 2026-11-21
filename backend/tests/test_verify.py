"""Phase 10 audit: the run-level verifier catches every mismatch it exists to catch.

``workflows/verify.py`` is the second, independent look at what a run claims (``03`` §2.2). The
coverage run showed its *detection* branches were mostly untested (54 %): the scenarios verified
correct outcomes, and only one forced mismatch. Here each check is fed states that contradict the
claimed outcome and must report a problem, plus a matching state it must accept.
"""

from collections.abc import Callable
from typing import Any

import factories as f
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Invoice, Lead, Opportunity, Quote
from app.models.enums import (
    CreditNoteStatus,
    OrderType,
    RefundStatus,
    ResolutionType,
    TicketStatus,
)
from app.workflows.verify import verify_outcome

Case = Callable[[Session], tuple[str, dict[str, Any]]]


def _resolved_ticket(s: Session, resolution: ResolutionType) -> Any:
    return f.make_ticket(s, status=TicketStatus.RESOLVED, resolution_type=resolution,
                         resolution_summary="done", resolved_at=f.NOW)


def _invoice(s: Session, number: str) -> Invoice:
    found = s.scalar(select(Invoice).where(Invoice.invoice_number == number))
    assert found is not None
    return found


# --- states that contradict the outcome a run reports ---------------------------------------------

def refund_not_processed(s: Session) -> tuple[str, dict[str, Any]]:
    ticket = _resolved_ticket(s, ResolutionType.REFUND)
    refund = f.make_refund(s, invoice_id=_invoice(s, "INV-1001").id, ticket_id=ticket.id,
                           status=RefundStatus.REQUESTED)
    s.flush()
    s.refresh(refund)
    s.refresh(ticket)
    return "refund", {"ticket_number": ticket.ticket_number, "refund_number": refund.refund_number}


def refund_for_another_ticket(s: Session) -> tuple[str, dict[str, Any]]:
    ticket, other = _resolved_ticket(s, ResolutionType.REFUND), f.make_ticket(s)
    refund = f.make_refund(s, invoice_id=_invoice(s, "INV-1001").id, ticket_id=other.id)
    s.flush()
    s.refresh(refund)
    s.refresh(ticket)
    return "refund", {"ticket_number": ticket.ticket_number, "refund_number": refund.refund_number}


def refund_amount_differs(s: Session) -> tuple[str, dict[str, Any]]:
    decision, data = refund_not_processed(s)
    return decision, {**data, "amount": "99999.00"}


def refund_missing(s: Session) -> tuple[str, dict[str, Any]]:
    ticket = _resolved_ticket(s, ResolutionType.REFUND)
    s.flush()
    s.refresh(ticket)
    return "refund", {"ticket_number": ticket.ticket_number, "refund_number": "RF-9999"}


def ticket_still_open(s: Session) -> tuple[str, dict[str, Any]]:
    ticket = f.make_ticket(s)                                  # open, not resolved
    order = f.make_replacement_order(s, source_ticket_id=ticket.id)
    s.flush()
    s.refresh(ticket)
    s.refresh(order)
    return "replacement", {"ticket_number": ticket.ticket_number,
                           "replacement_order": order.order_number}


def replacement_is_a_normal_order(s: Session) -> tuple[str, dict[str, Any]]:
    ticket = _resolved_ticket(s, ResolutionType.REPLACEMENT)
    order = f.make_order(s)                                    # a sale, not a replacement
    s.flush()
    s.refresh(ticket)
    s.refresh(order)
    return "replacement", {"ticket_number": ticket.ticket_number,
                           "replacement_order": order.order_number}


def replacement_for_another_ticket(s: Session) -> tuple[str, dict[str, Any]]:
    ticket, other = _resolved_ticket(s, ResolutionType.REPLACEMENT), f.make_ticket(s)
    order = f.make_replacement_order(s, source_ticket_id=other.id)
    s.flush()
    s.refresh(ticket)
    s.refresh(order)
    return "replacement", {"ticket_number": ticket.ticket_number,
                           "replacement_order": order.order_number}


def replacement_ticket_missing(s: Session) -> tuple[str, dict[str, Any]]:
    return "replacement", {"ticket_number": "TCK-9999", "replacement_order": "ORD-9999"}


def credit_note_for_another_ticket(s: Session) -> tuple[str, dict[str, Any]]:
    ticket, other = _resolved_ticket(s, ResolutionType.CREDIT_NOTE), f.make_ticket(s)
    note = f.make_credit_note(s, invoice_id=_invoice(s, "INV-1002").id, source_ticket_id=other.id)
    s.flush()
    s.refresh(ticket)
    s.refresh(note)
    return "credit_note", {"ticket_number": ticket.ticket_number,
                           "credit_note_number": note.credit_note_number}


def credit_note_missing(s: Session) -> tuple[str, dict[str, Any]]:
    return "credit_note", {"credit_note_number": "CN-9999"}


def order_without_a_quote(s: Session) -> tuple[str, dict[str, Any]]:
    order = f.make_order(s)
    s.flush()
    s.refresh(order)
    return "accept_quote", {"order_number": order.order_number}


def opportunity_of_another_lead(s: Session) -> tuple[str, dict[str, Any]]:
    opp = s.scalars(select(Opportunity)).first()
    assert opp is not None
    return "create_opportunity", {"opportunity_id": opp.id, "lead_id": (opp.lead_id or 0) + 999}


def lead_missing(s: Session) -> tuple[str, dict[str, Any]]:
    return "create_lead", {"lead_id": 999999}


def allocation_not_made(s: Session) -> tuple[str, dict[str, Any]]:
    return "allocate_payment", {"invoice_number": "INV-1002", "amount": "100.00"}


def allocation_invoice_missing(s: Session) -> tuple[str, dict[str, Any]]:
    return "allocate_payment", {"invoice_number": "INV-9999", "amount": "100.00"}


MISMATCHES: list[tuple[Case, str]] = [
    (refund_not_processed, "expected processed"),
    (refund_for_another_ticket, "not linked to the ticket"),
    (refund_amount_differs, "differs from the reported"),
    (refund_missing, "not found"),
    (ticket_still_open, "expected resolved/replacement"),
    (replacement_is_a_normal_order, "is not a replacement for this ticket"),
    (replacement_for_another_ticket, "is not a replacement for this ticket"),
    (replacement_ticket_missing, "ticket TCK-9999 not found"),
    (credit_note_for_another_ticket, "is not issued for this ticket"),
    (credit_note_missing, "not found"),
    (order_without_a_quote, "from the accepted quote not found"),
    (opportunity_of_another_lead, "not found"),
    (lead_missing, "lead 999999 not found"),
    (allocation_not_made, "no allocation of 100.00 to INV-1002"),
    (allocation_invoice_missing, "invoice INV-9999 not found"),
]


@pytest.mark.parametrize(("case", "expected"), MISMATCHES, ids=[c.__name__ for c, _ in MISMATCHES])
def test_a_contradicting_state_is_reported(db: Session, case: Case, expected: str) -> None:
    decision, data = case(db)
    problems = verify_outcome(db, decision, data)
    assert any(expected in p for p in problems), problems


# --- states that match the outcome ---------------------------------------------------------------

def test_matching_states_verify(db: Session) -> None:
    lead = db.scalars(select(Lead)).first()
    opp = db.scalars(select(Opportunity)).first()
    quote = db.scalars(select(Quote)).first()
    assert lead is not None and opp is not None and quote is not None
    order = f.make_order(db, quote_id=quote.id)
    ticket = _resolved_ticket(db, ResolutionType.CREDIT_NOTE)
    note = f.make_credit_note(db, invoice_id=_invoice(db, "INV-1002").id,
                              source_ticket_id=ticket.id, status=CreditNoteStatus.ISSUED)
    repl_ticket = _resolved_ticket(db, ResolutionType.REPLACEMENT)
    replacement = f.make_replacement_order(db, source_ticket_id=repl_ticket.id,
                                           order_type=OrderType.REPLACEMENT)
    db.flush()
    for row in (order, ticket, note, repl_ticket, replacement):
        db.refresh(row)
    assert verify_outcome(db, "create_lead", {"lead_id": lead.id}) == []
    assert verify_outcome(db, "create_opportunity",
                          {"opportunity_id": opp.id, "lead_id": opp.lead_id}) == []
    assert verify_outcome(db, "accept_quote", {"order_number": order.order_number}) == []
    assert verify_outcome(db, "credit_note", {"ticket_number": ticket.ticket_number,
                                              "credit_note_number": note.credit_note_number}) == []
    assert verify_outcome(db, "credit_note", {"credit_note_number": note.credit_note_number}) == []
    assert verify_outcome(db, "replacement", {"ticket_number": repl_ticket.ticket_number,
                                              "replacement_order": replacement.order_number}) == []
    assert verify_outcome(db, "allocate_payment",
                          {"invoice_number": "INV-1001", "amount": "141600.00"}) == []


@pytest.mark.parametrize("decision", ["no_action", "flag_duplicate_lead", "deny", "clarify"])
def test_decisions_without_writes_verify_trivially(db: Session, decision: str) -> None:
    assert verify_outcome(db, decision, {}) == []
