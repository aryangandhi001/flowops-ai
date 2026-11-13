"""Support tickets: intake, order resolution, classification, replacement, resolution
(docs/architecture/03-state-machines.md §3.4).

Finding "which order?" is a lookup, not a guess. :func:`order_candidates` narrows a customer's
orders by the explicit order number, then by product, then by delivery date. If more than one
order remains, nobody picks one silently: the caller asks for clarification or escalates
``ambiguous_match`` (in Config C the LLM may choose *among the listed candidates*, never invent
one).
"""

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailedError
from app.models import Customer, Order, OrderLine, Product, SupportTicket
from app.models.enums import (
    OrderStatus,
    OrderType,
    ResolutionType,
    TicketCategory,
    TicketChannel,
    TicketPriority,
    TicketStatus,
)
from app.policies import engine as pe
from app.services.support.states import TICKET

# Categories that are about a delivered physical item.
DELIVERY_ISSUES = {TicketCategory.DAMAGED_ITEM, TicketCategory.WRONG_ITEM,
                   TicketCategory.MISSING_ITEM, TicketCategory.LATE_DELIVERY}


def ticket_by_number(session: Session, number: str, *, lock: bool = False) -> SupportTicket:
    query = select(SupportTicket).where(SupportTicket.ticket_number == number)
    ticket = session.scalar(
        query.with_for_update().execution_options(populate_existing=True)
        if lock else query)
    if ticket is None:
        raise NotFoundError(f"ticket {number} not found")
    return ticket


def order_candidates(session: Session, *, customer: Customer, order_number: str | None = None,
                     product_sku: str | None = None, delivered_on_or_after: dt.date | None = None
                     ) -> list[Order]:
    """Standard orders of this customer matching every hint given (hints only ever narrow)."""
    query = select(Order).where(Order.customer_id == customer.id,
                                Order.order_type == OrderType.STANDARD)
    if order_number:
        query = query.where(Order.order_number == order_number)
    if product_sku:
        query = query.where(Order.id.in_(
            select(OrderLine.order_id).join(Product).where(Product.sku == product_sku)))
    if delivered_on_or_after:
        query = query.where(Order.delivered_at >= dt.datetime.combine(
            delivered_on_or_after, dt.time(), tzinfo=dt.UTC))
    return list(session.scalars(query.order_by(Order.ordered_at.desc())))


def create(session: Session, *, customer: Customer | None, order: Order | None,
           channel: TicketChannel, subject: str, description: str, created_by: int,
           contact_id: int | None = None) -> SupportTicket:
    if order is not None and customer is not None and order.customer_id != customer.id:
        raise ValidationFailedError("the order does not belong to this customer")
    customer_id = customer.id if customer else (order.customer_id if order else None)
    ticket = SupportTicket(customer_id=customer_id,
                           order_id=order.id if order else None, contact_id=contact_id,
                           channel=channel, subject=subject, description=description,
                           status=TicketStatus.OPEN, created_by=created_by)
    session.add(ticket)
    session.flush()
    session.refresh(ticket, ["ticket_number"])
    return ticket


def priority_for(policies: pe.PolicySet, category: TicketCategory, order: Order | None
                 ) -> TicketPriority:
    """Deterministic priority: high-value orders and delivery problems rank higher."""
    high_value = order is not None and pe.is_high_value_order(policies,
                                                              order_total=order.total_amount)
    if high_value and category in DELIVERY_ISSUES:
        return TicketPriority.URGENT
    if high_value or category in (TicketCategory.DAMAGED_ITEM, TicketCategory.BILLING_DISPUTE):
        return TicketPriority.HIGH
    return TicketPriority.LOW if category == TicketCategory.GENERAL_INQUIRY \
        else TicketPriority.MEDIUM


def classify(session: Session, ticket: SupportTicket, *, category: TicketCategory,
             order: Order | None, policies: pe.PolicySet) -> None:
    if order is not None:
        if ticket.customer_id is not None and order.customer_id != ticket.customer_id:
            raise ValidationFailedError("the order does not belong to the ticket's customer")
        ticket.order_id = order.id
        ticket.customer_id = order.customer_id
    ticket.category = category
    ticket.priority = priority_for(policies, category, order)
    if ticket.status == TicketStatus.OPEN:
        TICKET.apply(ticket, TicketStatus.IN_PROGRESS)


def create_replacement(session: Session, *, ticket: SupportTicket, parent: Order,
                       created_by: int) -> Order:
    """Zero-value copy of the parent's physical lines. One per ticket (partial unique index)."""
    if ticket.order_id != parent.id:
        raise ValidationFailedError("replacement must be for the ticket's order")
    replacement = Order(customer_id=parent.customer_id, order_type=OrderType.REPLACEMENT,
                        parent_order_id=parent.id, source_ticket_id=ticket.id,
                        status=OrderStatus.CREATED, subtotal=0, tax_amount=0, total_amount=0,
                        created_by=created_by)
    session.add(replacement)
    session.flush()
    lines = session.execute(select(OrderLine, Product).join(Product).where(
        OrderLine.order_id == parent.id, Product.is_physical)).all()
    if not lines:
        raise ValidationFailedError("the order has no physical items to replace")
    for line, _product in lines:
        session.add(OrderLine(order_id=replacement.id, product_id=line.product_id,
                              quantity=line.quantity, unit_price=0, line_total=0))
    session.flush()
    session.refresh(replacement, ["order_number"])
    return replacement


def has_physical_items(session: Session, order: Order) -> bool:
    return session.scalar(select(OrderLine.id).join(Product).where(
        OrderLine.order_id == order.id, Product.is_physical).limit(1)) is not None


def resolve(ticket: SupportTicket, *, resolution: ResolutionType, summary: str,
            now: dt.datetime) -> None:
    TICKET.apply(ticket, TicketStatus.RESOLVED)
    ticket.resolution_type = resolution
    ticket.resolution_summary = summary
    ticket.resolved_at = now
