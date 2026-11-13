"""issue_credit_note: standalone credit, approval-gated above the configured limit."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import Permission
from app.models import CreditNote
from app.models.enums import ApprovalActionType
from app.policies import engine as pe
from app.services.finance import credit_notes, payments, refunds
from app.tools.context import ToolContext
from app.tools.registry import ApprovalTarget, HandlerResult, ToolSpec


class CreditNoteArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    invoice_number: Annotated[str, Field(pattern=r"^INV-\d{4,9}$")]
    amount: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
    reason_code: Annotated[str, Field(min_length=2, max_length=40, pattern=r"^[a-z_]+$")]
    reason_text: Annotated[str | None, Field(max_length=500)] = None
    ticket_number: Annotated[str | None, Field(pattern=r"^TCK-\d{4,9}$")] = None


def _policy(ctx: ToolContext, a: CreditNoteArgs) -> pe.PolicyDecision:
    invoice = refunds.invoice_by_number(ctx.session, a.invoice_number)
    return pe.credit_note_issue(ctx.policies, amount=a.amount, covered_by_refund_approval=False,
                                outstanding=payments.invoice_outstanding(invoice))


def _target(ctx: ToolContext, a: CreditNoteArgs) -> ApprovalTarget:
    invoice = refunds.invoice_by_number(ctx.session, a.invoice_number)
    return ApprovalTarget("invoice", invoice.id, a.amount)


def _issue(ctx: ToolContext, a: CreditNoteArgs) -> HandlerResult:
    invoice = refunds.invoice_by_number(ctx.session, a.invoice_number, lock=True)
    ticket = refunds.ticket_by_number(ctx.session, a.ticket_number) if a.ticket_number else None
    note = credit_notes.issue(ctx.session, invoice=invoice, amount=a.amount,
                              reason_code=a.reason_code, reason_text=a.reason_text,
                              ticket_id=ticket.id if ticket else None,
                              approval_request_id=ctx.approval_request_id,
                              created_by=ctx.actor.id)
    return HandlerResult("credit_note", note.id, {
        "credit_note_number": note.credit_note_number, "invoice_number": invoice.invoice_number,
        "amount": note.amount, "invoice_status": invoice.status,
        "invoice_outstanding": payments.invoice_outstanding(invoice)})


def _post(ctx: ToolContext, a: CreditNoteArgs, r: HandlerResult) -> list[str]:
    note = ctx.session.get(CreditNote, r.entity_id, populate_existing=True)
    return [] if note is not None and note.amount == a.amount else ["credit note not stored"]


ISSUE_CREDIT_NOTE = ToolSpec(
    name="issue_credit_note", description="Credit an invoice without moving cash.",
    input_model=CreditNoteArgs, permission=Permission.CREDIT_NOTE_ISSUE, critical=True,
    entity_type="credit_note", handler=_issue, policy=_policy,
    approval_action=ApprovalActionType.CREDIT_NOTE_ISSUE, approval_target=_target,
    postconditions=_post)
