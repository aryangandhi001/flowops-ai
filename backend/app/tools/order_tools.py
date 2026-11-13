"""Sales → Finance tools: accept_quote (emits order.created) and generate_invoice."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import Permission
from app.models import Invoice, Order
from app.policies import engine as pe
from app.services.finance import invoices
from app.services.sales import quotes
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, ToolSpec


class QuoteRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    quote_number: Annotated[str, Field(pattern=r"^QT-\d{4,9}$")]


class OrderRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    order_number: Annotated[str, Field(pattern=r"^ORD-\d{4,9}$")]


def _accept_policy(ctx: ToolContext, a: QuoteRef) -> pe.PolicyDecision:
    quote = quotes.quote_by_number(ctx.session, a.quote_number)
    customer = quotes.customer_for(ctx.session, quotes.company_of_quote(ctx.session, quote))
    return pe.order_for_customer(ctx.policies,
                                 credit_hold=bool(customer and customer.credit_hold))


def _accept(ctx: ToolContext, a: QuoteRef) -> HandlerResult:
    quote = quotes.quote_by_number(ctx.session, a.quote_number, lock=True)
    order = quotes.accept(ctx.session, quote=quote, today=ctx.clock.now().date(),
                          default_terms_days=ctx.policies.get("finance.default_payment_terms_days"),
                          created_by=ctx.actor.id)
    ctx.emit("order.created", "order", order.id,
             {"order_number": order.order_number, "total_amount": order.total_amount})
    return HandlerResult("order", order.id, {
        "order_number": order.order_number, "quote_number": quote.quote_number,
        "total_amount": order.total_amount, "status": order.status})


def _accept_post(ctx: ToolContext, a: QuoteRef, r: HandlerResult) -> list[str]:
    order = ctx.session.get(Order, r.entity_id, populate_existing=True)
    return [] if order is not None and order.total_amount == order.subtotal + order.tax_amount \
        else ["order was not created consistently"]


ACCEPT_QUOTE = ToolSpec(
    name="accept_quote", description="Accept an approved quote; creates the order.",
    input_model=QuoteRef, permission=Permission.QUOTE_ACCEPT, critical=True,
    entity_type="order", handler=_accept, policy=_accept_policy, postconditions=_accept_post)


def _generate(ctx: ToolContext, a: OrderRef) -> HandlerResult:
    order = invoices.order_by_number(ctx.session, a.order_number, lock=True)
    invoice, created = invoices.generate(ctx.session, order=order,
                                         issue_date=ctx.clock.now().date())
    return HandlerResult("invoice", invoice.id, {
        "invoice_number": invoice.invoice_number, "order_number": order.order_number,
        "total_amount": invoice.total_amount, "created": created})


def _generate_post(ctx: ToolContext, a: OrderRef, r: HandlerResult) -> list[str]:
    invoice = ctx.session.get(Invoice, r.entity_id, populate_existing=True)
    order = invoices.order_by_number(ctx.session, a.order_number)
    if (invoice is None or invoice.order_id != order.id
            or invoice.total_amount != order.total_amount):
        return ["invoice does not bill exactly its order"]
    return []


GENERATE_INVOICE = ToolSpec(
    name="generate_invoice", description="Invoice an order (idempotent: one invoice per order).",
    input_model=OrderRef, permission=Permission.INVOICE_GENERATE, entity_type="invoice",
    handler=_generate, postconditions=_generate_post)
