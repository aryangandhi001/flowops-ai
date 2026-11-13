"""Quote acceptance: approved quote -> accepted, opportunity -> won, customer, order (one txn).

The order and its ``order.created`` outbox event are written in the same transaction by the
executor, so an order can never exist without the signal that Finance must invoice it.
"""

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailedError
from app.core.money import money
from app.models import Company, Customer, Opportunity, Order, OrderLine, Quote, QuoteLine
from app.models.enums import OpportunityStage, OrderStatus, OrderType, QuoteStatus
from app.services.sales.states import OPPORTUNITY, QUOTE


def quote_by_number(session: Session, number: str, *, lock: bool = False) -> Quote:
    query = select(Quote).where(Quote.quote_number == number)
    quote = session.scalar(
        query.with_for_update().execution_options(populate_existing=True)
        if lock else query)
    if quote is None:
        raise NotFoundError(f"quote {number} not found")
    return quote


def company_of_quote(session: Session, quote: Quote) -> Company:
    opportunity = session.get(Opportunity, quote.opportunity_id)
    assert opportunity is not None
    company = session.get(Company, opportunity.company_id)
    assert company is not None
    return company


def customer_for(session: Session, company: Company) -> Customer | None:
    return session.scalar(select(Customer).where(Customer.company_id == company.id))


def accept(session: Session, *, quote: Quote, today: dt.date, default_terms_days: int,
           created_by: int) -> Order:
    if quote.valid_until < today:
        raise ValidationFailedError(f"quote {quote.quote_number} expired on {quote.valid_until}")
    QUOTE.apply(quote, QuoteStatus.ACCEPTED)            # only an approved quote can be accepted
    opportunity = session.get(Opportunity, quote.opportunity_id, with_for_update=True,
                              populate_existing=True)
    assert opportunity is not None
    if opportunity.stage == OpportunityStage.PROSPECTING:
        OPPORTUNITY.apply(opportunity, OpportunityStage.QUOTED, attr="stage")
    OPPORTUNITY.apply(opportunity, OpportunityStage.WON, attr="stage")
    company = company_of_quote(session, quote)
    customer = customer_for(session, company)
    if customer is None:
        customer = Customer(company_id=company.id, payment_terms_days=default_terms_days)
        session.add(customer)
        session.flush()
    taxable = money(quote.subtotal - quote.discount_amount)
    order = Order(customer_id=customer.id, quote_id=quote.id, order_type=OrderType.STANDARD,
                  status=OrderStatus.CREATED, subtotal=taxable, tax_amount=quote.tax_amount,
                  total_amount=money(taxable + quote.tax_amount), created_by=created_by)
    session.add(order)
    session.flush()
    for line in session.scalars(select(QuoteLine).where(QuoteLine.quote_id == quote.id)):
        session.add(OrderLine(order_id=order.id, product_id=line.product_id,
                              quantity=line.quantity, unit_price=line.unit_price,
                              line_total=line.line_total))
    session.flush()
    session.refresh(order, ["order_number"])
    return order
