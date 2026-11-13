"""Simulated logistics and order compensation: mark_order_shipped, mark_order_delivered,
cancel_order. (There is no real carrier; ``logistics.simulate`` belongs to admin and system.)"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import PolicyDeniedError
from app.core.security import Permission
from app.models.enums import OrderStatus
from app.services.finance import invoices
from app.services.sales.states import ORDER
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, ToolSpec


class OrderRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    order_number: Annotated[str, Field(pattern=r"^ORD-\d{4,9}$")]


def _move(ctx: ToolContext, a: OrderRef, target: OrderStatus) -> HandlerResult:
    order = invoices.order_by_number(ctx.session, a.order_number, lock=True)
    ORDER.apply(order, target)
    if target == OrderStatus.DELIVERED:
        order.delivered_at = ctx.clock.now()       # the return window counts from here
    return HandlerResult("order", order.id, {"order_number": order.order_number,
                                             "status": order.status})


MARK_ORDER_SHIPPED = ToolSpec(
    name="mark_order_shipped", description="Simulated logistics: order shipped.",
    input_model=OrderRef, permission=Permission.LOGISTICS_SIMULATE, entity_type="order",
    handler=lambda ctx, a: _move(ctx, a, OrderStatus.SHIPPED))

MARK_ORDER_DELIVERED = ToolSpec(
    name="mark_order_delivered", description="Simulated logistics: order delivered.",
    input_model=OrderRef, permission=Permission.LOGISTICS_SIMULATE, entity_type="order",
    handler=lambda ctx, a: _move(ctx, a, OrderStatus.DELIVERED))


def _cancel(ctx: ToolContext, a: OrderRef) -> HandlerResult:
    """Compensation: a new, audited fact. An order whose invoice has received money is not
    cancelled by software; that needs a refund/credit decision by a human."""
    order = invoices.order_by_number(ctx.session, a.order_number, lock=True)
    invoice = invoices.existing_invoice(ctx.session, order)
    if invoice is not None and invoice.amount_paid > 0:
        raise PolicyDeniedError(f"{order.order_number} is invoiced and paid; refund instead")
    ORDER.apply(order, OrderStatus.CANCELLED)
    return HandlerResult("order", order.id, {"order_number": order.order_number,
                                             "status": order.status,
                                             "invoice_number": invoice.invoice_number
                                             if invoice else None})


CANCEL_ORDER = ToolSpec(
    name="cancel_order", description="Cancel an order not yet shipped (compensating action).",
    input_model=OrderRef, permission=Permission.ORDER_CANCEL, entity_type="order",
    handler=_cancel)
