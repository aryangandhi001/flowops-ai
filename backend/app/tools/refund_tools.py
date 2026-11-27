"""Refund tools: request_refund, process_refund (approval-gated), settle_refund (gateway)."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.errors import DependencyUnavailableError
from app.core.security import Permission
from app.models import CreditNote, Invoice, RefundPayout, RefundRequest, SimGatewayPayout
from app.models.enums import ApprovalActionType, RefundStatus
from app.policies import engine as pe
from app.services.finance import refunds
from app.services.finance.states import REFUND, derive_invoice_status
from app.tools.context import ToolContext
from app.tools.registry import ApprovalTarget, HandlerResult, ToolSpec

InvoiceNumber = Annotated[str, Field(pattern=r"^INV-\d{4,9}$")]
RefundNumber = Annotated[str, Field(pattern=r"^RF-\d{4,9}$")]
TicketNumber = Annotated[str, Field(pattern=r"^TCK-\d{4,9}$")]
Amount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- request_refund -------------------------------------------------------------------------------

class RequestRefundArgs(_Args):
    invoice_number: InvoiceNumber
    amount: Amount
    reason_code: Annotated[str, Field(min_length=2, max_length=40, pattern=r"^[a-z_]+$")]
    ticket_number: TicketNumber | None = None


def _request_policy(ctx: ToolContext, a: RequestRefundArgs) -> pe.PolicyDecision:
    invoice = refunds.invoice_by_number(ctx.session, a.invoice_number)
    order = refunds.order_of(ctx.session, invoice)
    return pe.refund_eligibility(ctx.policies, now=ctx.clock.now(), order_status=order.status,
                                 delivered_at=order.delivered_at, amount=a.amount,
                                 refundable_balance=refunds.refundable_balance(ctx.session,
                                                                               invoice))


def _request_handler(ctx: ToolContext, a: RequestRefundArgs) -> HandlerResult:
    invoice = refunds.invoice_by_number(ctx.session, a.invoice_number, lock=True)
    ticket = refunds.ticket_by_number(ctx.session, a.ticket_number) if a.ticket_number else None
    refund = refunds.create_request(ctx.session, invoice=invoice, ticket=ticket, amount=a.amount,
                                    reason_code=a.reason_code, requested_by=ctx.actor.id)
    return HandlerResult("refund_request", refund.id, {
        "refund_number": refund.refund_number, "invoice_number": invoice.invoice_number,
        "amount": refund.amount, "status": refund.status})


def _request_post(ctx: ToolContext, a: RequestRefundArgs, r: HandlerResult) -> list[str]:
    refund = ctx.session.get(RefundRequest, r.entity_id, populate_existing=True)
    if refund is None or refund.status != RefundStatus.REQUESTED or refund.amount != a.amount:
        return ["refund request was not stored as requested"]
    return []


REQUEST_REFUND = ToolSpec(
    name="request_refund", description="Create a refund request against a paid invoice.",
    input_model=RequestRefundArgs, permission=Permission.REFUND_REQUEST,
    entity_type="refund_request", handler=_request_handler, policy=_request_policy,
    postconditions=_request_post)


# --- process_refund -------------------------------------------------------------------------------

class RefundRefArgs(_Args):
    refund_number: RefundNumber


def _process_policy(ctx: ToolContext, a: RefundRefArgs) -> pe.PolicyDecision:
    refund = refunds.refund_by_number(ctx.session, a.refund_number)
    # Refuse an action the record's state cannot take *before* any approval is requested.
    if refund.status not in (RefundStatus.REQUESTED, RefundStatus.PENDING_APPROVAL,
                             RefundStatus.APPROVED):
        REFUND.check(refund.status, RefundStatus.PROCESSING)
    return pe.refund_processing(ctx.policies,
                                cumulative_refunds=refunds.cumulative_refunds(ctx.session, refund))


def _process_target(ctx: ToolContext, a: RefundRefArgs) -> ApprovalTarget:
    refund = refunds.refund_by_number(ctx.session, a.refund_number)
    return ApprovalTarget("refund_request", refund.id, refund.amount)


def _process_on_approval(ctx: ToolContext, a: RefundRefArgs) -> None:
    refunds.mark_pending_approval(ctx.session,
                                  refunds.refund_by_number(ctx.session, a.refund_number, lock=True))


def _process_handler(ctx: ToolContext, a: RefundRefArgs) -> HandlerResult:
    refund = refunds.refund_by_number(ctx.session, a.refund_number, lock=True)
    if ctx.approval_request_id is not None:
        refund.approval_request_id = ctx.approval_request_id
    refunds.start_processing(refund)
    return HandlerResult("refund_request", refund.id, {
        "refund_number": refund.refund_number, "amount": refund.amount, "status": refund.status})


def _process_post(ctx: ToolContext, a: RefundRefArgs, r: HandlerResult) -> list[str]:
    refund = ctx.session.get(RefundRequest, r.entity_id, populate_existing=True)
    return [] if refund and refund.status == RefundStatus.PROCESSING else [
        "refund is not in processing"]


PROCESS_REFUND = ToolSpec(
    name="process_refund", description="Authorize a refund for payout (may require approval).",
    input_model=RefundRefArgs, permission=Permission.REFUND_PROCESS, critical=True,
    entity_type="refund_request", handler=_process_handler, policy=_process_policy,
    approval_action=ApprovalActionType.REFUND_PROCESS, approval_target=_process_target,
    on_approval_requested=_process_on_approval, postconditions=_process_post)


# --- settle_refund --------------------------------------------------------------------------------

def payout_key(refund_number: str) -> str:
    return f"payout:{refund_number}"


def _settle_handler(ctx: ToolContext, a: RefundRefArgs) -> HandlerResult:
    from app.gateway.base import (
        GatewayRejectedError,
        GatewayTimeoutError,
        PayoutAwaitingManualError,
    )

    refund = refunds.refund_by_number(ctx.session, a.refund_number, lock=True)
    if refund.status == RefundStatus.PROCESSED:
        # Already settled, e.g. by the stuck-payout reconciler while this run's process was down
        # (01 §8.3). "Settle" means "make sure it is settled": report it and pay nothing.
        note = ctx.session.scalar(select(CreditNote).where(
            CreditNote.refund_request_id == refund.id))
        return HandlerResult("refund_request", refund.id, {
            "refund_number": refund.refund_number, "status": refund.status,
            "amount": refund.amount, "gateway_reference": refund.gateway_reference,
            "payout_replayed": True, "already_settled": True,
            "credit_note_number": note.credit_note_number if note else None})
    if refund.status != RefundStatus.PROCESSING:
        REFUND.check(refund.status, RefundStatus.PROCESSED)   # raises a typed error
    invoice = ctx.session.get_one(Invoice, refund.invoice_id, populate_existing=True)
    received = invoice.amount_paid - invoice.amount_refunded
    if refund.amount > received:
        # Last check before money leaves: Txn 2 could never record this payout (the invoice
        # CHECK refunded <= paid), so it must not be made. Fail the refund for a person to see.
        refunds.fail(refund, f"refund {refund.amount} exceeds the {received} left of the payment")
        return HandlerResult("refund_request", refund.id, {
            "refund_number": refund.refund_number, "status": refund.status,
            "failure_reason": refund.failure_reason})
    try:
        payout = ctx.gateway.payout(idempotency_key=payout_key(refund.refund_number),
                                    refund_number=refund.refund_number, amount=refund.amount)
    except PayoutAwaitingManualError:
        # Manual payout mode (production, gap P2): nobody has recorded paying it from the bank
        # yet. Not a failure: the refund stays in `processing`, shown under "Payouts to make",
        # until finance records the UTR (record_refund_payout), which completes it.
        return HandlerResult("refund_request", refund.id, {
            "refund_number": refund.refund_number, "status": refund.status,
            "amount": refund.amount, "awaiting_payout": True})
    except GatewayTimeoutError as exc:
        # Unknown outcome: leave the refund in `processing`; a retry uses the same key.
        raise DependencyUnavailableError("payout gateway did not respond; retry later") from exc
    except GatewayRejectedError as exc:
        refunds.fail(refund, str(exc))
        return HandlerResult("refund_request", refund.id, {
            "refund_number": refund.refund_number, "status": refund.status,
            "failure_reason": refund.failure_reason})
    note = refunds.settle(ctx.session, refund=refund, gateway_reference=payout.gateway_reference,
                          now=ctx.clock.now(), created_by=ctx.actor.id)
    return HandlerResult("refund_request", refund.id, {
        "refund_number": refund.refund_number, "status": refund.status, "amount": refund.amount,
        "gateway_reference": payout.gateway_reference, "payout_replayed": payout.replayed,
        "credit_note_number": note.credit_note_number})


def _settle_post(ctx: ToolContext, a: RefundRefArgs, r: HandlerResult) -> list[str]:
    s = ctx.session
    refund = s.get(RefundRequest, r.entity_id, populate_existing=True)
    if refund is None:
        return ["refund vanished"]
    if refund.status == RefundStatus.FAILED:
        return []
    if r.data.get("awaiting_payout"):
        # Manual mode, nothing paid yet: still processing, and no payout recorded for it.
        recorded = s.scalar(select(RefundPayout.id).where(
            RefundPayout.refund_request_id == refund.id))
        return [] if refund.status == RefundStatus.PROCESSING and recorded is None else [
            "refund awaiting payout is not in processing, or a payout is already recorded"]
    problems = []
    manual = getattr(ctx.gateway, "manual", False)
    payout = s.scalar(select(RefundPayout).where(RefundPayout.refund_request_id == refund.id)
                      ) if manual else s.scalar(select(SimGatewayPayout).where(
        SimGatewayPayout.idempotency_key == payout_key(refund.refund_number)))
    if refund.status != RefundStatus.PROCESSED or refund.gateway_reference is None:
        problems.append("refund is not processed with a gateway reference")
    if payout is None or payout.amount != refund.amount:
        problems.append("gateway ledger does not show a payout of the refund amount")
    elif manual and getattr(payout, "reference", None) != refund.gateway_reference:
        problems.append("refund reference differs from the recorded bank reference")
    invoice = s.get(Invoice, refund.invoice_id, populate_existing=True)
    if invoice is None or invoice.status != derive_invoice_status(
            total=invoice.total_amount, paid=invoice.amount_paid,
            refunded=invoice.amount_refunded, credited=invoice.amount_credited):
        problems.append("invoice status does not match its amounts")
    return problems


SETTLE_REFUND = ToolSpec(
    name="settle_refund", description="Pay out a refund in processing and record the result.",
    input_model=RefundRefArgs, permission=Permission.REFUND_PROCESS, critical=True,
    entity_type="refund_request", handler=_settle_handler, postconditions=_settle_post)


# --- reject_refund --------------------------------------------------------------------------------

def _reject(ctx: ToolContext, a: RefundRefArgs) -> HandlerResult:
    """Close a refund whose approval was rejected or expired, so nothing is left pending."""
    from app.models import ApprovalRequest, SupportTicket
    from app.models.enums import ApprovalStatus, TicketStatus
    from app.services.support.states import TICKET

    refund = refunds.refund_by_number(ctx.session, a.refund_number, lock=True)
    decided = ctx.session.scalar(select(ApprovalRequest).where(
        ApprovalRequest.entity_type == "refund_request", ApprovalRequest.entity_id == refund.id,
        ApprovalRequest.status.in_([ApprovalStatus.REJECTED, ApprovalStatus.EXPIRED])))
    if decided is None:
        from app.core.errors import PolicyDeniedError
        raise PolicyDeniedError("a refund is rejected only after its approval was refused")
    REFUND.apply(refund, RefundStatus.REJECTED)
    if refund.ticket_id is not None:
        ticket = ctx.session.get(SupportTicket, refund.ticket_id)
        if ticket is not None and ticket.status == TicketStatus.PENDING_APPROVAL:
            TICKET.apply(ticket, TicketStatus.IN_PROGRESS)
    return HandlerResult("refund_request", refund.id, {"refund_number": refund.refund_number,
                                                       "status": refund.status})


REJECT_REFUND = ToolSpec(
    name="reject_refund", description="Close a refund whose approval was refused or expired.",
    input_model=RefundRefArgs, permission=Permission.REFUND_PROCESS,
    entity_type="refund_request", handler=_reject)
