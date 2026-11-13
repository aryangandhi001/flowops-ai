"""Qualification, opportunities and quotes (docs/architecture/03-state-machines.md §3.1-3.2).

Prices come only from the product catalog; tax only from the active GST policy; arithmetic only
from ``core.money``. A quote row cannot be written with numbers that do not add up (CHECK
constraints), and no caller, human or model, supplies a price or a total.
"""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailedError
from app.core.money import apply_rate, money, percentage_of
from app.models import Lead, Opportunity, Product, Quote, QuoteLine
from app.models.enums import LeadStatus, OpportunityStage, QuoteStatus
from app.services.sales.states import LEAD, OPPORTUNITY, QUOTE


def lead_by_id(session: Session, lead_id: int, *, lock: bool = False) -> Lead:
    lead = session.get(Lead, lead_id, with_for_update=lock, populate_existing=lock)
    if lead is None:
        raise NotFoundError(f"lead {lead_id} not found")
    return lead


def opportunity_by_id(session: Session, opportunity_id: int, *, lock: bool = False
                      ) -> Opportunity:
    opp = session.get(Opportunity, opportunity_id, with_for_update=lock, populate_existing=lock)
    if opp is None:
        raise NotFoundError(f"opportunity {opportunity_id} not found")
    return opp


def apply_qualification(lead: Lead, *, score: int, qualified: bool, reason: str | None) -> None:
    lead.qualification_score = score
    if qualified:
        LEAD.apply(lead, LeadStatus.QUALIFIED)
    else:
        LEAD.apply(lead, LeadStatus.DISQUALIFIED)
        lead.disqualification_reason = (reason or "below minimum score")[:200]


def convert(session: Session, lead: Lead, *, owner_id: int) -> Opportunity:
    LEAD.apply(lead, LeadStatus.CONVERTED)          # only a qualified lead converts
    opp = Opportunity(lead_id=lead.id, company_id=lead.company_id, owner_id=owner_id,
                      stage=OpportunityStage.PROSPECTING)
    session.add(opp)
    session.flush()
    return opp


@dataclass(frozen=True)
class PricedLine:
    product: Product
    quantity: int
    unit_price: Decimal
    line_total: Decimal


@dataclass(frozen=True)
class QuoteAmounts:
    lines: list[PricedLine]
    subtotal: Decimal
    discount_amount: Decimal
    tax_amount: Decimal
    total: Decimal


def price(session: Session, items: list[tuple[str, int]], *, discount_pct: Decimal,
          gst_rate: Decimal) -> QuoteAmounts:
    """Catalog prices x quantities; discount on the subtotal; GST on the discounted amount."""
    if not items:
        raise ValidationFailedError("a quote needs at least one line")
    skus = [sku for sku, _ in items]
    if len(set(skus)) != len(skus):
        raise ValidationFailedError("each product may appear only once per quote")
    products = {p.sku: p for p in session.scalars(select(Product).where(Product.sku.in_(skus),
                                                                         Product.is_active))}
    missing = sorted(set(skus) - products.keys())
    if missing:
        raise NotFoundError(f"unknown or inactive products: {missing}")
    lines = [PricedLine(products[sku], qty, products[sku].unit_price,
                        money(products[sku].unit_price * qty)) for sku, qty in items]
    subtotal = money(sum((line.line_total for line in lines), Decimal(0)))
    discount = percentage_of(subtotal, discount_pct)
    tax = apply_rate(subtotal - discount, gst_rate)
    return QuoteAmounts(lines, subtotal, discount, tax, money(subtotal - discount + tax))


def create_quote(session: Session, *, opportunity: Opportunity, amounts: QuoteAmounts,
                 discount_pct: Decimal, gst_rate: Decimal, valid_until: dt.date,
                 created_by: int) -> Quote:
    live = session.scalars(select(Quote).where(
        Quote.opportunity_id == opportunity.id,
        Quote.status.in_([QuoteStatus.DRAFT, QuoteStatus.PENDING_APPROVAL,
                          QuoteStatus.APPROVED]))).all()
    for old in live:                                 # a new revision supersedes the live one
        if old.status == QuoteStatus.PENDING_APPROVAL:
            raise ValidationFailedError(f"{old.quote_number} is awaiting approval")
        QUOTE.apply(old, QuoteStatus.SUPERSEDED)
    session.flush()
    revision = (session.scalar(select(func.max(Quote.revision))
                               .where(Quote.opportunity_id == opportunity.id)) or 0) + 1
    quote = Quote(opportunity_id=opportunity.id, revision=revision, status=QuoteStatus.DRAFT,
                  subtotal=amounts.subtotal, discount_pct=discount_pct,
                  discount_amount=amounts.discount_amount, tax_rate=gst_rate,
                  tax_amount=amounts.tax_amount, total=amounts.total, valid_until=valid_until,
                  created_by=created_by)
    session.add(quote)
    session.flush()
    for line in amounts.lines:
        session.add(QuoteLine(quote_id=quote.id, product_id=line.product.id,
                              quantity=line.quantity, unit_price=line.unit_price,
                              line_total=line.line_total))
    if opportunity.stage == OpportunityStage.PROSPECTING:
        OPPORTUNITY.apply(opportunity, OpportunityStage.QUOTED, attr="stage")
    opportunity.expected_value = amounts.total
    session.flush()
    session.refresh(quote, ["quote_number"])
    return quote
