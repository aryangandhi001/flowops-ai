"""Sales pipeline tools: qualify_lead, create_opportunity, create_quote, issue_quote."""

import datetime as dt
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import Permission
from app.core.text import SKU_PATTERN
from app.models import Quote
from app.models.enums import ApprovalActionType, QuoteStatus
from app.policies import engine as pe
from app.services.sales import leads, opportunities, quotes
from app.services.sales.states import QUOTE
from app.tools.context import ToolContext
from app.tools.registry import ApprovalTarget, HandlerResult, ToolSpec

Discount = Annotated[Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2)]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LeadRef(_Args):
    lead_id: Annotated[int, Field(gt=0)]


def _score(ctx: ToolContext, a: LeadRef) -> int:
    lead = opportunities.lead_by_id(ctx.session, a.lead_id)
    return pe.qualification_score(
        company_resolved=True, contact_identified=lead.contact_id is not None,
        product_identified=True, quantity=lead.quantity, budget=lead.budget_amount,
        list_value=leads.lead_list_value(ctx.session, lead))


def _qualify(ctx: ToolContext, a: LeadRef) -> HandlerResult:
    lead = opportunities.lead_by_id(ctx.session, a.lead_id, lock=True)
    score = _score(ctx, a)
    decision = pe.lead_qualification(ctx.policies, score=score)
    opportunities.apply_qualification(lead, score=score, qualified=decision.allowed,
                                      reason="; ".join(decision.violations) or None)
    return HandlerResult("lead", lead.id, {"lead_id": lead.id, "score": score,
                                           "status": lead.status})


QUALIFY_LEAD = ToolSpec(
    name="qualify_lead", description="Score a new lead deterministically; qualify or disqualify.",
    input_model=LeadRef, permission=Permission.LEAD_QUALIFY, entity_type="lead",
    handler=_qualify)


def _convert(ctx: ToolContext, a: LeadRef) -> HandlerResult:
    lead = opportunities.lead_by_id(ctx.session, a.lead_id, lock=True)
    opp = opportunities.convert(ctx.session, lead, owner_id=ctx.actor.id)
    return HandlerResult("opportunity", opp.id, {"opportunity_id": opp.id, "lead_id": lead.id,
                                                 "stage": opp.stage})


CREATE_OPPORTUNITY = ToolSpec(
    name="create_opportunity", description="Convert a qualified lead into an opportunity.",
    input_model=LeadRef, permission=Permission.OPPORTUNITY_CREATE, entity_type="opportunity",
    handler=_convert)


class QuoteLineArg(_Args):
    product_sku: Annotated[str, Field(pattern=SKU_PATTERN)]
    quantity: Annotated[int, Field(gt=0, le=100000)]


class CreateQuoteArgs(_Args):
    opportunity_id: Annotated[int, Field(gt=0)]
    lines: Annotated[list[QuoteLineArg], Field(min_length=1, max_length=20)]
    discount_pct: Discount = Decimal("0")


def _create_policy(ctx: ToolContext, a: CreateQuoteArgs) -> pe.PolicyDecision:
    decision = pe.quote_discount(ctx.policies, discount_pct=a.discount_pct)
    # Creating a draft is never gated; only the hard cap blocks it. Approval happens at issue.
    return decision if not decision.allowed else pe.PolicyDecision(
        allowed=True, policy_refs=decision.policy_refs)


def _create_quote(ctx: ToolContext, a: CreateQuoteArgs) -> HandlerResult:
    opp = opportunities.opportunity_by_id(ctx.session, a.opportunity_id, lock=True)
    gst = ctx.policies.get("sales.gst_rate")
    amounts = opportunities.price(ctx.session, [(x.product_sku, x.quantity) for x in a.lines],
                                  discount_pct=a.discount_pct, gst_rate=gst)
    valid_until = ctx.clock.now().date() + dt.timedelta(
        days=ctx.policies.get("sales.quote_validity_days"))
    quote = opportunities.create_quote(ctx.session, opportunity=opp, amounts=amounts,
                                       discount_pct=a.discount_pct, gst_rate=gst,
                                       valid_until=valid_until, created_by=ctx.actor.id)
    return HandlerResult("quote", quote.id, {
        "quote_number": quote.quote_number, "revision": quote.revision,
        "subtotal": quote.subtotal, "discount_amount": quote.discount_amount,
        "tax_amount": quote.tax_amount, "total": quote.total, "status": quote.status})


CREATE_QUOTE = ToolSpec(
    name="create_quote", description="Draft a quote from catalog prices (discount capped).",
    input_model=CreateQuoteArgs, permission=Permission.QUOTE_CREATE, entity_type="quote",
    handler=_create_quote, policy=_create_policy)


class QuoteRef(_Args):
    quote_number: Annotated[str, Field(pattern=r"^QT-\d{4,9}$")]


def _issue_policy(ctx: ToolContext, a: QuoteRef) -> pe.PolicyDecision:
    quote = quotes.quote_by_number(ctx.session, a.quote_number)
    if quote.status not in (QuoteStatus.DRAFT, QuoteStatus.PENDING_APPROVAL):
        QUOTE.check(quote.status, QuoteStatus.APPROVED)      # raises before any approval request
    return pe.quote_discount(ctx.policies, discount_pct=quote.discount_pct)


def _issue_target(ctx: ToolContext, a: QuoteRef) -> ApprovalTarget:
    quote = quotes.quote_by_number(ctx.session, a.quote_number)
    return ApprovalTarget("quote", quote.id, quote.total)


def _issue_on_approval(ctx: ToolContext, a: QuoteRef) -> None:
    quote = quotes.quote_by_number(ctx.session, a.quote_number, lock=True)
    if quote.status == QuoteStatus.DRAFT:
        QUOTE.apply(quote, QuoteStatus.PENDING_APPROVAL)


def _issue(ctx: ToolContext, a: QuoteRef) -> HandlerResult:
    quote = quotes.quote_by_number(ctx.session, a.quote_number, lock=True)
    if ctx.approval_request_id is not None:
        quote.approval_request_id = ctx.approval_request_id
    QUOTE.apply(quote, QuoteStatus.APPROVED)
    return HandlerResult("quote", quote.id, {"quote_number": quote.quote_number,
                                             "status": quote.status, "total": quote.total})


def _issue_post(ctx: ToolContext, a: QuoteRef, r: HandlerResult) -> list[str]:
    quote = ctx.session.get(Quote, r.entity_id, populate_existing=True)
    return [] if quote is not None and quote.status == QuoteStatus.APPROVED else [
        "quote is not approved"]


ISSUE_QUOTE = ToolSpec(
    name="issue_quote", description="Approve a draft quote for the customer; discounts above the "
    "auto-approve limit need a sales manager.", input_model=QuoteRef,
    permission=Permission.QUOTE_CREATE, critical=True, entity_type="quote", handler=_issue,
    policy=_issue_policy, approval_action=ApprovalActionType.QUOTE_DISCOUNT,
    approval_target=_issue_target, on_approval_requested=_issue_on_approval,
    postconditions=_issue_post)
