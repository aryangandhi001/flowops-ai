"""Sales intake: create_lead (with exact and fuzzy duplicate detection)."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import Permission
from app.core.text import SKU_PATTERN
from app.models import Lead
from app.services.sales import leads
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, ToolSpec


class CreateLeadArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    company_name: Annotated[str, Field(min_length=2, max_length=200)]
    product_sku: Annotated[str, Field(pattern=SKU_PATTERN)]
    company_domain: Annotated[str | None, Field(max_length=253)] = None
    industry: Annotated[str | None, Field(max_length=80)] = None
    contact_name: Annotated[str | None, Field(max_length=160)] = None
    contact_email: Annotated[str | None, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")] = None
    quantity: Annotated[int | None, Field(gt=0, le=100000)] = None
    budget_amount: Annotated[Decimal | None, Field(ge=0, max_digits=14, decimal_places=2)] = None
    source: Annotated[str, Field(min_length=2, max_length=40)] = "api"
    confirm_new_company: bool = False   # set only after a human resolved a possible duplicate


def _create_lead(ctx: ToolContext, a: CreateLeadArgs) -> HandlerResult:
    s = ctx.session
    product = leads.product_by_sku(s, a.product_sku)
    match = leads.resolve_or_create_company(s, name=a.company_name, domain=a.company_domain,
                                            industry=a.industry,
                                            allow_similar=a.confirm_new_company)
    assert match.company is not None
    contact = leads.contact_for(s, company=match.company, full_name=a.contact_name,
                                email=a.contact_email)
    lead = leads.create_lead(s, company=match.company, contact=contact, product=product,
                             quantity=a.quantity, budget=a.budget_amount, source=a.source,
                             created_by=ctx.actor.id)
    return HandlerResult("lead", lead.id, {
        "lead_id": lead.id, "company_id": match.company.id, "company_created": match.created,
        "contact_id": contact.id if contact else None, "product_sku": product.sku,
        "status": lead.status})


def _post(ctx: ToolContext, a: CreateLeadArgs, r: HandlerResult) -> list[str]:
    lead = ctx.session.get(Lead, r.entity_id, populate_existing=True)
    return [] if lead is not None and lead.status == "new" else ["lead was not stored as new"]


CREATE_LEAD = ToolSpec(
    name="create_lead", description="Create a lead, reusing or creating the company; refuses "
    "duplicates and holds look-alike companies for human confirmation.",
    input_model=CreateLeadArgs, permission=Permission.LEAD_CREATE, entity_type="lead",
    handler=_create_lead, postconditions=_post)
