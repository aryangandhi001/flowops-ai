"""Support tools: create_ticket, classify_ticket, create_replacement_order, resolve_ticket."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import ValidationFailedError
from app.core.security import Permission
from app.models import Order, SupportTicket
from app.models.enums import ResolutionType, TicketCategory, TicketChannel, TicketStatus
from app.policies import engine as pe
from app.services.finance import invoices as invoice_svc
from app.services.finance import payments as payment_svc
from app.services.support import tickets
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, ToolSpec

TicketNo = Annotated[str, Field(pattern=r"^TCK-\d{4,9}$")]
OrderNo = Annotated[str, Field(pattern=r"^ORD-\d{4,9}$")]
CustomerNo = Annotated[str, Field(pattern=r"^CUST-\d{4,9}$")]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CreateTicketArgs(_Args):
    channel: TicketChannel
    subject: Annotated[str, Field(min_length=3, max_length=200)]
    description: Annotated[str, Field(min_length=1, max_length=5000)]   # untrusted text
    customer_number: CustomerNo | None = None
    order_number: OrderNo | None = None


def _create(ctx: ToolContext, a: CreateTicketArgs) -> HandlerResult:
    s = ctx.session
    customer = payment_svc.customer_by_number(s, a.customer_number) if a.customer_number else None
    order = invoice_svc.order_by_number(s, a.order_number) if a.order_number else None
    ticket = tickets.create(s, customer=customer, order=order, channel=a.channel,
                            subject=a.subject, description=a.description,
                            created_by=ctx.actor.id)
    return HandlerResult("support_ticket", ticket.id, {
        "ticket_number": ticket.ticket_number, "status": ticket.status,
        "order_number": a.order_number, "customer_number": a.customer_number})


CREATE_TICKET = ToolSpec(
    name="create_ticket", description="Open a support ticket.", input_model=CreateTicketArgs,
    permission=Permission.TICKET_CREATE, entity_type="support_ticket", handler=_create)


class ClassifyArgs(_Args):
    ticket_number: TicketNo
    category: TicketCategory
    order_number: OrderNo | None = None


def _classify(ctx: ToolContext, a: ClassifyArgs) -> HandlerResult:
    ticket = tickets.ticket_by_number(ctx.session, a.ticket_number, lock=True)
    order = invoice_svc.order_by_number(ctx.session, a.order_number) if a.order_number else (
        ctx.session.get(Order, ticket.order_id) if ticket.order_id else None)
    tickets.classify(ctx.session, ticket, category=a.category, order=order, policies=ctx.policies)
    return HandlerResult("support_ticket", ticket.id, {
        "ticket_number": ticket.ticket_number, "category": ticket.category,
        "priority": ticket.priority, "status": ticket.status,
        "order_number": order.order_number if order else None})


CLASSIFY_TICKET = ToolSpec(
    name="classify_ticket", description="Set category, link the order, compute priority.",
    input_model=ClassifyArgs, permission=Permission.TICKET_UPDATE,
    entity_type="support_ticket", handler=_classify)


class TicketRef(_Args):
    ticket_number: TicketNo


def _replacement_order(ctx: ToolContext, ticket: SupportTicket) -> Order:
    if ticket.order_id is None:
        raise ValidationFailedError("the ticket is not linked to an order")
    order = ctx.session.get(Order, ticket.order_id)
    assert order is not None
    return order


def _replacement_policy(ctx: ToolContext, a: TicketRef) -> pe.PolicyDecision:
    ticket = tickets.ticket_by_number(ctx.session, a.ticket_number)
    order = _replacement_order(ctx, ticket)
    return pe.replacement_eligibility(ctx.policies, now=ctx.clock.now(),
                                      order_status=order.status, delivered_at=order.delivered_at,
                                      physical_items=tickets.has_physical_items(ctx.session,
                                                                                order))


def _replacement(ctx: ToolContext, a: TicketRef) -> HandlerResult:
    ticket = tickets.ticket_by_number(ctx.session, a.ticket_number, lock=True)
    parent = _replacement_order(ctx, ticket)
    replacement = tickets.create_replacement(ctx.session, ticket=ticket, parent=parent,
                                             created_by=ctx.actor.id)
    # Emitted like any order; the invoice handler skips zero-value orders.
    ctx.emit("order.created", "order", replacement.id,
             {"order_number": replacement.order_number, "total_amount": replacement.total_amount})
    return HandlerResult("order", replacement.id, {
        "order_number": replacement.order_number, "parent_order_number": parent.order_number,
        "ticket_number": ticket.ticket_number, "total_amount": replacement.total_amount})


CREATE_REPLACEMENT_ORDER = ToolSpec(
    name="create_replacement_order", description="Ship a zero-value replacement for a ticket.",
    input_model=TicketRef, permission=Permission.REPLACEMENT_CREATE, critical=True,
    entity_type="order", handler=_replacement, policy=_replacement_policy)


class ResolveArgs(_Args):
    ticket_number: TicketNo
    resolution_type: ResolutionType
    summary: Annotated[str, Field(min_length=3, max_length=1000)]


def _resolve(ctx: ToolContext, a: ResolveArgs) -> HandlerResult:
    ticket = tickets.ticket_by_number(ctx.session, a.ticket_number, lock=True)
    tickets.resolve(ticket, resolution=a.resolution_type, summary=a.summary, now=ctx.clock.now())
    return HandlerResult("support_ticket", ticket.id, {
        "ticket_number": ticket.ticket_number, "status": ticket.status,
        "resolution_type": ticket.resolution_type})


def _resolve_post(ctx: ToolContext, a: ResolveArgs, r: HandlerResult) -> list[str]:
    ticket = ctx.session.get(SupportTicket, r.entity_id, populate_existing=True)
    return [] if ticket is not None and ticket.status == TicketStatus.RESOLVED else [
        "ticket is not resolved"]


RESOLVE_TICKET = ToolSpec(
    name="resolve_ticket", description="Mark a ticket resolved with its resolution.",
    input_model=ResolveArgs, permission=Permission.TICKET_RESOLVE,
    entity_type="support_ticket", handler=_resolve, postconditions=_resolve_post)
