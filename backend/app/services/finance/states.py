"""Finance state machines (docs/architecture/03-state-machines.md §3.5-3.7).

Invoice *payment* status is never chosen by a caller: it is derived from the amounts
(:func:`derive_invoice_status`) and the move is then checked against ``INVOICE_PAYMENT``.
"""

from decimal import Decimal

from app.models.enums import CreditNoteStatus as C
from app.models.enums import InvoiceStatus as I
from app.models.enums import PaymentStatus as P
from app.models.enums import ReconciliationStatus as RS
from app.models.enums import RefundStatus as F
from app.services.state_machine import StateMachine

INVOICE_PAYMENT = StateMachine("invoice", I, initial=[I.ISSUED], transitions={
    I.ISSUED: [I.PARTIALLY_PAID, I.PAID, I.VOID],
    I.PARTIALLY_PAID: [I.PAID],
})

INVOICE_RECONCILIATION = StateMachine(
    "invoice_reconciliation", RS, initial=[RS.UNRECONCILED], transitions={
        RS.UNRECONCILED: [RS.RECONCILED, RS.NEEDS_REVIEW],
        RS.NEEDS_REVIEW: [RS.RECONCILED],
        RS.RECONCILED: [RS.NEEDS_REVIEW],
    })

PAYMENT = StateMachine("payment", P, initial=[P.UNMATCHED], transitions={
    P.UNMATCHED: [P.PARTIALLY_ALLOCATED, P.ALLOCATED, P.FLAGGED_DUPLICATE, P.NEEDS_REVIEW],
    P.PARTIALLY_ALLOCATED: [P.ALLOCATED],
    P.NEEDS_REVIEW: [P.PARTIALLY_ALLOCATED, P.ALLOCATED],
    P.FLAGGED_DUPLICATE: [P.NEEDS_REVIEW],
})

# `processing` is the explicit "we may have paid" state; a refund is reported as issued only in
# `processed`, which the database ties to a gateway reference.
REFUND = StateMachine("refund_request", F, initial=[F.REQUESTED], transitions={
    F.REQUESTED: [F.APPROVED, F.PENDING_APPROVAL, F.REJECTED],
    F.PENDING_APPROVAL: [F.APPROVED, F.REJECTED],
    F.APPROVED: [F.PROCESSING],
    F.PROCESSING: [F.PROCESSED, F.FAILED],
})

CREDIT_NOTE = StateMachine("credit_note", C, initial=[C.ISSUED], transitions={
    C.ISSUED: [C.VOID],
})


def outstanding(*, total: Decimal, paid: Decimal, refunded: Decimal, credited: Decimal) -> Decimal:
    """``total - credited - (paid - refunded)``: the same formula as the invoice CHECKs and the
    ``invoice_balances`` view."""
    return total - credited - (paid - refunded)


def derive_invoice_status(*, total: Decimal, paid: Decimal, refunded: Decimal,
                          credited: Decimal) -> I:
    """The only payment status consistent with the amounts (``ck_invoices_status_matches_amounts``).

    ``paid`` means settled: nothing outstanding, by payment and/or credit. Void is never derived;
    it is an explicit action allowed only while nothing has been paid.
    """
    rest = outstanding(total=total, paid=paid, refunded=refunded, credited=credited)
    if rest < 0:
        raise ValueError(f"settlement exceeds total by {-rest}")
    if rest == 0:
        return I.PAID
    return I.PARTIALLY_PAID if paid - refunded > 0 else I.ISSUED
