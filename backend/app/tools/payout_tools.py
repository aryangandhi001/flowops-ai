"""Manual payouts (Phase 12, gap P2): recording that finance paid a refund from the bank.

Human-only tools (``HUMAN_ONLY_TOOLS``): they run through the full ToolExecutor (permission,
validation, idempotency, hash-chained audit, postconditions) but are not in the workflow registry,
so no workflow and no model can claim a payout was made.

* ``record_refund_payout``: the UTR, method, amount and date of the bank transfer. The amount must
  equal the refund; a UTR can settle only one refund. Recording it completes the refund exactly as
  a provider's payout would (processed, paired credit note, invoice amounts) and resolves the
  customer's ticket (owner's decision: the ticket closes when the money was sent, not at approval).
* ``correct_refund_payout_reference``: a finance manager fixes a mistyped UTR, with a reason. The
  audit row keeps the old and the new value; amount, date and refund cannot be changed (the
  database grants the application role an UPDATE on the ``reference`` column only).
"""

import datetime as dt
import re
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.clock import BUSINESS_TIMEZONE
from app.core.errors import DuplicateRecordError, ValidationFailedError
from app.core.security import Permission
from app.models import Invoice, RefundPayout, RefundRequest, SupportTicket
from app.models.enums import PayoutMethod, RefundStatus, ResolutionType, TicketStatus
from app.services.finance import refunds
from app.services.finance.states import REFUND, derive_invoice_status
from app.services.support import tickets
from app.services.support.states import TICKET
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, ToolSpec

RefundNumber = Annotated[str, Field(pattern=r"^RF-\d{4,9}$")]
Amount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
# NEFT/RTGS UTRs are 16-22 characters, IMPS/UPI references 12 digits, cheque numbers 6.
UTR = re.compile(r"^[A-Z0-9]{6,22}$")
OPEN_TICKET = (TicketStatus.OPEN, TicketStatus.IN_PROGRESS, TicketStatus.PENDING_APPROVAL)


def _normalise_reference(value: object) -> str:
    text = re.sub(r"[\s-]", "", str(value)).upper()
    if not UTR.match(text):
        raise ValueError("enter the bank reference (UTR) as 6 to 22 letters and digits")
    return text


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RecordPayoutArgs(_Args):
    refund_number: RefundNumber
    reference: str = Field(description="Bank reference (UTR / RRN / cheque number)")
    method: PayoutMethod
    amount: Amount
    paid_on: dt.date
    note: str | None = Field(default=None, max_length=500)

    _ref = field_validator("reference", mode="before")(_normalise_reference)


class CorrectReferenceArgs(_Args):
    refund_number: RefundNumber
    reference: str
    reason: str = Field(min_length=5, max_length=500)

    _ref = field_validator("reference", mode="before")(_normalise_reference)


def _business_today(ctx: ToolContext) -> dt.date:
    from zoneinfo import ZoneInfo
    return ctx.clock.now().astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()


def _taken_by(ctx: ToolContext, reference: str) -> str | None:
    return ctx.session.scalar(
        select(RefundRequest.refund_number)
        .join(RefundPayout, RefundPayout.refund_request_id == RefundRequest.id)
        .where(RefundPayout.reference == reference))


# --- record_refund_payout -----------------------------------------------------------------------

def _record(ctx: ToolContext, a: RecordPayoutArgs) -> HandlerResult:
    refund = refunds.refund_by_number(ctx.session, a.refund_number, lock=True)
    if refund.status != RefundStatus.PROCESSING:
        REFUND.check(refund.status, RefundStatus.PROCESSED)   # raises a typed error
    problems = []
    if a.amount != refund.amount:
        problems.append({"field": "amount", "msg": f"the refund is {refund.amount}; record "
                         "exactly that amount (a part payment cannot settle a refund)"})
    if a.paid_on > _business_today(ctx):
        problems.append({"field": "paid_on", "msg": "the payment date cannot be in the future"})
    if problems:
        raise ValidationFailedError("the payout does not match the refund",
                                    extra={"errors": problems})
    taken = _taken_by(ctx, a.reference)
    if taken is not None:
        raise DuplicateRecordError(f"bank reference {a.reference} already settled refund {taken}")
    ctx.session.add(RefundPayout(refund_request_id=refund.id, reference=a.reference,
                                 method=a.method, amount=a.amount, paid_on=a.paid_on,
                                 recorded_by=ctx.actor.id, note=a.note))
    try:
        ctx.session.flush()
    except IntegrityError as exc:            # a concurrent recording of the same UTR or refund
        raise DuplicateRecordError("this payout or bank reference was just recorded") from exc
    note = refunds.settle(ctx.session, refund=refund, gateway_reference=a.reference,
                          now=ctx.clock.now(), created_by=ctx.actor.id)
    ticket_number = None
    if refund.ticket_id is not None:
        ticket = ctx.session.get(SupportTicket, refund.ticket_id, with_for_update=True)
        if ticket is not None and ticket.status in OPEN_TICKET:
            if ticket.status == TicketStatus.OPEN:
                TICKET.apply(ticket, TicketStatus.IN_PROGRESS)
            tickets.resolve(ticket, resolution=ResolutionType.REFUND, now=ctx.clock.now(),
                            summary=f"Refund {refund.refund_number} of ₹{refund.amount} paid "
                                    f"from the bank ({a.reference}).")
            ticket_number = ticket.ticket_number
    return HandlerResult("refund_request", refund.id, {
        "refund_number": refund.refund_number, "status": refund.status, "amount": refund.amount,
        "reference": a.reference, "method": a.method, "paid_on": a.paid_on.isoformat(),
        "credit_note_number": note.credit_note_number, "ticket_resolved": ticket_number})


def _record_post(ctx: ToolContext, a: RecordPayoutArgs, r: HandlerResult) -> list[str]:
    s = ctx.session
    refund = s.get(RefundRequest, r.entity_id, populate_existing=True)
    if refund is None:
        return ["refund vanished"]
    problems = []
    payout = s.scalar(select(RefundPayout).where(RefundPayout.refund_request_id == refund.id))
    if payout is None or payout.amount != refund.amount or payout.reference != a.reference:
        problems.append("the recorded payout does not match the refund")
    if refund.status != RefundStatus.PROCESSED or refund.gateway_reference != a.reference:
        problems.append("refund is not processed with the bank reference")
    invoice = s.get(Invoice, refund.invoice_id, populate_existing=True)
    if invoice is None or invoice.status != derive_invoice_status(
            total=invoice.total_amount, paid=invoice.amount_paid,
            refunded=invoice.amount_refunded, credited=invoice.amount_credited):
        problems.append("invoice status does not match its amounts")
    if r.data.get("ticket_resolved"):
        ticket = s.get(SupportTicket, refund.ticket_id, populate_existing=True)
        if ticket is None or ticket.status != TicketStatus.RESOLVED:
            problems.append("the customer's ticket was not resolved")
    return problems


RECORD_REFUND_PAYOUT = ToolSpec(
    name="record_refund_payout",
    description="Record that a refund was paid from the bank (UTR); completes the refund.",
    input_model=RecordPayoutArgs, permission=Permission.REFUND_PROCESS, critical=True,
    entity_type="refund_request", handler=_record, postconditions=_record_post)


# --- correct_refund_payout_reference ------------------------------------------------------------

def _correct(ctx: ToolContext, a: CorrectReferenceArgs) -> HandlerResult:
    refund = refunds.refund_by_number(ctx.session, a.refund_number, lock=True)
    payout = ctx.session.scalar(select(RefundPayout).where(
        RefundPayout.refund_request_id == refund.id).with_for_update())
    if payout is None:
        raise ValidationFailedError(f"refund {refund.refund_number} has no recorded payout")
    if payout.reference == a.reference:
        raise ValidationFailedError("the new bank reference is the same as the recorded one")
    taken = _taken_by(ctx, a.reference)
    if taken is not None:
        raise DuplicateRecordError(f"bank reference {a.reference} already settled refund {taken}")
    old = payout.reference
    payout.reference = a.reference
    refund.gateway_reference = a.reference
    ctx.session.flush()
    return HandlerResult("refund_request", refund.id, {
        "refund_number": refund.refund_number, "old_reference": old,
        "reference": a.reference, "reason": a.reason})


def _correct_post(ctx: ToolContext, a: CorrectReferenceArgs, r: HandlerResult) -> list[str]:
    refund = ctx.session.get(RefundRequest, r.entity_id, populate_existing=True)
    payout = ctx.session.scalar(select(RefundPayout).where(
        RefundPayout.refund_request_id == r.entity_id))
    ok = (refund is not None and payout is not None and payout.reference == a.reference
          and refund.gateway_reference == a.reference)
    return [] if ok else ["the corrected reference was not stored on both records"]


CORRECT_REFUND_PAYOUT_REFERENCE = ToolSpec(
    name="correct_refund_payout_reference",
    description="Correct a mistyped bank reference on a recorded refund payout (with a reason).",
    input_model=CorrectReferenceArgs, permission=Permission.REFUND_APPROVE, critical=True,
    entity_type="refund_request", handler=_correct, postconditions=_correct_post)

PAYOUT_TOOLS = (RECORD_REFUND_PAYOUT, CORRECT_REFUND_PAYOUT_REFERENCE)
