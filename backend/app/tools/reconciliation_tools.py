"""reconcile_invoice (docs/architecture/03-state-machines.md §3.5, reconciliation dimension).

Reconciled means: the invoice's ``amount_paid`` equals the sum of its allocations, and every
payment allocated to it is in good standing. Anything else is ``needs_review``: reconciliation
never "fixes" numbers, it only states whether they agree.
"""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.core.security import Permission
from app.models import Payment, PaymentAllocation
from app.models.enums import PaymentStatus, ReconciliationStatus
from app.services.finance import refunds
from app.services.finance.states import INVOICE_RECONCILIATION
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, ToolSpec

GOOD_STANDING = (PaymentStatus.ALLOCATED, PaymentStatus.PARTIALLY_ALLOCATED)


class InvoiceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    invoice_number: Annotated[str, Field(pattern=r"^INV-\d{4,9}$")]


def _reconcile(ctx: ToolContext, a: InvoiceRef) -> HandlerResult:
    s = ctx.session
    invoice = refunds.invoice_by_number(s, a.invoice_number, lock=True)
    allocated = Decimal(s.scalars(select(func.coalesce(func.sum(PaymentAllocation.amount), 0))
                                  .where(PaymentAllocation.invoice_id == invoice.id)).one())
    troubled = s.scalars(select(Payment.payment_reference).join(PaymentAllocation).where(
        PaymentAllocation.invoice_id == invoice.id,
        Payment.status.not_in(GOOD_STANDING))).all()
    problems = []
    if allocated != invoice.amount_paid:
        problems.append(f"amount_paid {invoice.amount_paid} but allocations sum to {allocated}")
    if troubled:
        problems.append(f"payments not in good standing: {', '.join(troubled)}")
    target = ReconciliationStatus.NEEDS_REVIEW if problems else ReconciliationStatus.RECONCILED
    INVOICE_RECONCILIATION.apply(invoice, target, attr="reconciliation_status")
    invoice.reconciled_at = ctx.clock.now() if target == ReconciliationStatus.RECONCILED else None
    return HandlerResult("invoice", invoice.id, {
        "invoice_number": invoice.invoice_number, "reconciliation_status": target,
        "allocated": allocated, "amount_paid": invoice.amount_paid, "problems": problems})


RECONCILE_INVOICE = ToolSpec(
    name="reconcile_invoice", description="Check that an invoice's payments and allocations "
    "agree; mark it reconciled or needs_review.", input_model=InvoiceRef,
    permission=Permission.INVOICE_RECONCILE, entity_type="invoice", handler=_reconcile)
