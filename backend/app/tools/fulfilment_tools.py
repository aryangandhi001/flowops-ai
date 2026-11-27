"""Fulfilment (Phase 12, owner's decision 2026-11-27): people record that an order was shipped and
delivered.

Before this, only the seed world and the benchmark could move an order (``mark_order_shipped`` /
``mark_order_delivered``, permission ``logistics.simulate``: admin and system), so on a production
install no order could ever be delivered, and refunds and replacements (which need a delivered
order inside the return window) were impossible for anything sold in FlowOps.

Human-only tools (``HUMAN_ONLY_TOOLS``) behind ``order.fulfil`` (sales managers, support agents,
admins). The workflow tools and their permission are unchanged, so no workflow, model or
benchmark scenario can reach these.

* ``ship_order``: created -> shipped.
* ``deliver_order``: shipped -> delivered on a date (default today on the business clock, never
  in the future). The return window counts from that date, so a delivery recorded late keeps its
  real date.
"""

import datetime as dt
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import BUSINESS_TIMEZONE
from app.core.errors import ValidationFailedError
from app.core.security import Permission
from app.models import Order
from app.models.enums import OrderStatus
from app.services.finance import invoices
from app.services.sales.states import ORDER
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, Postconditions, ToolSpec

OrderNumber = Annotated[str, Field(pattern=r"^ORD-\d{4,9}$")]
IST = ZoneInfo(BUSINESS_TIMEZONE)


class ShipArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    order_number: OrderNumber


class DeliverArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    order_number: OrderNumber
    delivered_on: dt.date | None = Field(default=None, description="defaults to today")


def _ship(ctx: ToolContext, a: ShipArgs) -> HandlerResult:
    order = invoices.order_by_number(ctx.session, a.order_number, lock=True)
    ORDER.apply(order, OrderStatus.SHIPPED)             # only from created; typed error otherwise
    ctx.session.flush()
    return HandlerResult("order", order.id, {"order_number": order.order_number,
                                             "status": order.status})


def _deliver(ctx: ToolContext, a: DeliverArgs) -> HandlerResult:
    now = ctx.clock.now()
    today = now.astimezone(IST).date()
    on = a.delivered_on or today
    if on > today:
        msg = "the delivery date cannot be in the future"
        raise ValidationFailedError(msg, extra={"errors": [{"field": "delivered_on", "msg": msg}]})
    order = invoices.order_by_number(ctx.session, a.order_number, lock=True)
    ORDER.apply(order, OrderStatus.DELIVERED)            # only from shipped
    order.delivered_at = now if on == today else dt.datetime.combine(on, dt.time(12), IST)
    ctx.session.flush()
    return HandlerResult("order", order.id, {"order_number": order.order_number,
                                             "status": order.status,
                                             "delivered_on": on.isoformat()})


def _post(target: OrderStatus) -> Postconditions:
    def check(ctx: ToolContext, a: Any, r: HandlerResult) -> list[str]:
        order = ctx.session.get(Order, r.entity_id, populate_existing=True)
        if order is None or order.status != target:
            return [f"order is not {target}"]
        if target == OrderStatus.DELIVERED and order.delivered_at is None:
            return ["delivered order has no delivery time"]
        return []
    return check


SHIP_ORDER = ToolSpec(
    name="ship_order", description="Record that an order was shipped.",
    input_model=ShipArgs, permission=Permission.ORDER_FULFIL, entity_type="order",
    handler=_ship, postconditions=_post(OrderStatus.SHIPPED))

DELIVER_ORDER = ToolSpec(
    name="deliver_order", description="Record that an order was delivered, and on which date.",
    input_model=DeliverArgs, permission=Permission.ORDER_FULFIL, entity_type="order",
    handler=_deliver, postconditions=_post(OrderStatus.DELIVERED))

FULFILMENT_TOOLS = (SHIP_ORDER, DELIVER_ORDER)
