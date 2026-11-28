"""Standalone credit notes: reduce what a customer owes without moving cash (e.g. a damaged item
on an invoice that has not been paid yet). Credit notes paired with refunds are created by
``refunds.settle``; this module covers the standalone case."""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.errors import ValidationFailedError
from app.core.money import money
from app.models import CreditNote, Invoice
from app.models.enums import InvoiceKind
from app.services.finance.states import INVOICE_PAYMENT, derive_invoice_status, outstanding


def issue(session: Session, *, invoice: Invoice, amount: Decimal, reason_code: str,
          reason_text: str | None, ticket_id: int | None, approval_request_id: object,
          created_by: int) -> CreditNote:
    # The policy check refuses this first in configs A and C; Config B's reduced executor has no
    # policy engine, so the service must refuse it with a typed error itself.
    if invoice.kind == InvoiceKind.OPENING_BALANCE:
        raise ValidationFailedError(
            f"{invoice.invoice_number} is an opening balance from the accounting software; "
            "credit notes for it are issued there")
    rest = outstanding(total=invoice.total_amount, paid=invoice.amount_paid,
                       refunded=invoice.amount_refunded, credited=invoice.amount_credited)
    if amount > rest:
        raise ValidationFailedError(
            f"credit {money(amount)} exceeds the outstanding {money(rest)} on "
            f"{invoice.invoice_number}",
            extra={"invoice_number": invoice.invoice_number, "outstanding": str(money(rest))})
    invoice.amount_credited = money(invoice.amount_credited + amount)
    new_status = derive_invoice_status(total=invoice.total_amount, paid=invoice.amount_paid,
                                       refunded=invoice.amount_refunded,
                                       credited=invoice.amount_credited)
    if new_status != invoice.status:
        INVOICE_PAYMENT.apply(invoice, new_status)
    note = CreditNote(invoice_id=invoice.id, source_ticket_id=ticket_id, amount=money(amount),
                      reason_code=reason_code, reason_text=reason_text,
                      approval_request_id=approval_request_id, created_by=created_by)
    session.add(note)
    session.flush()
    session.refresh(note, ["credit_note_number"])
    return note
