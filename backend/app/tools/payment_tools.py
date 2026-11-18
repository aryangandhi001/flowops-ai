"""Finance payment tools: record_payment (emits payment.recorded), allocate, flag."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.core.security import Permission
from app.models import Payment
from app.models.enums import PaymentMethod
from app.services.finance import payments, refunds
from app.services.finance.states import derive_invoice_status
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, ToolSpec

Reference = Annotated[str, Field(min_length=4, max_length=64, pattern=r"^[A-Z0-9][A-Z0-9\-]+$")]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RecordPaymentArgs(_Args):
    payment_reference: Reference
    amount: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
    received_at: AwareDatetime     # a naive time is ambiguous (and cannot be hashed canonically)
    payer_name: Annotated[str, Field(min_length=1, max_length=200)]
    method: PaymentMethod
    customer_number: Annotated[str | None, Field(pattern=r"^CUST-\d{4,9}$")] = None
    memo: Annotated[str | None, Field(max_length=500)] = None


def _record(ctx: ToolContext, a: RecordPaymentArgs) -> HandlerResult:
    customer = payments.customer_by_number(ctx.session, a.customer_number) \
        if a.customer_number else None
    payment = payments.record(ctx.session, reference=a.payment_reference, customer=customer,
                              amount=a.amount, received_at=a.received_at,
                              payer_name=a.payer_name, memo=a.memo, method=a.method)
    ctx.emit("payment.recorded", "payment", payment.id,
             {"payment_reference": payment.payment_reference})
    return HandlerResult("payment", payment.id, {
        "payment_reference": payment.payment_reference, "amount": payment.amount,
        "status": payment.status})


RECORD_PAYMENT = ToolSpec(
    name="record_payment", description="Record money received (bank/UPI import).",
    input_model=RecordPaymentArgs, permission=Permission.PAYMENT_RECORD,
    entity_type="payment", handler=_record)


class AllocateArgs(_Args):
    payment_reference: Reference
    invoice_number: Annotated[str, Field(pattern=r"^INV-\d{4,9}$")]
    amount: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]


def _allocate(ctx: ToolContext, a: AllocateArgs) -> HandlerResult:
    # Lock order: payment, then invoice (every allocation path uses the same order).
    payment = payments.payment_by_reference(ctx.session, a.payment_reference, lock=True)
    invoice = refunds.invoice_by_number(ctx.session, a.invoice_number, lock=True)
    payments.allocate(ctx.session, payment=payment, invoice=invoice, amount=a.amount)
    return HandlerResult("payment", payment.id, {
        "payment_reference": payment.payment_reference, "invoice_number": invoice.invoice_number,
        "amount": a.amount, "payment_status": payment.status, "invoice_status": invoice.status,
        "invoice_outstanding": payments.invoice_outstanding(invoice)})


def _allocate_post(ctx: ToolContext, a: AllocateArgs, r: HandlerResult) -> list[str]:
    invoice = refunds.invoice_by_number(ctx.session, a.invoice_number)
    ctx.session.refresh(invoice)
    if invoice.status != derive_invoice_status(total=invoice.total_amount, paid=invoice.amount_paid,
                                               refunded=invoice.amount_refunded,
                                               credited=invoice.amount_credited):
        return ["invoice status does not match its amounts"]
    return []


ALLOCATE_PAYMENT = ToolSpec(
    name="allocate_payment", description="Apply part or all of a payment to an invoice.",
    input_model=AllocateArgs, permission=Permission.PAYMENT_ALLOCATE, critical=True,
    entity_type="payment", handler=_allocate, postconditions=_allocate_post)


class FlagArgs(_Args):
    payment_reference: Reference
    status: Literal["flagged_duplicate", "needs_review"]
    reason: Annotated[str, Field(min_length=3, max_length=300)]


def _flag(ctx: ToolContext, a: FlagArgs) -> HandlerResult:
    payment = payments.payment_by_reference(ctx.session, a.payment_reference, lock=True)
    payments.flag(payment, a.status)
    return HandlerResult("payment", payment.id, {
        "payment_reference": payment.payment_reference, "status": payment.status,
        "reason": a.reason})


def _flag_post(ctx: ToolContext, a: FlagArgs, r: HandlerResult) -> list[str]:
    payment = ctx.session.get(Payment, r.entity_id, populate_existing=True)
    return [] if payment is not None and payment.status == a.status else ["payment not flagged"]


FLAG_PAYMENT = ToolSpec(
    name="flag_payment", description="Hold a payment for human review.",
    input_model=FlagArgs, permission=Permission.PAYMENT_FLAG, entity_type="payment",
    handler=_flag, postconditions=_flag_post)
