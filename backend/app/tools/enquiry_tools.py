"""Website enquiries (Phase 14): two intake tools for the ``system`` principal, two for people.

``record_enquiry`` (public API) and ``prepare_enquiry`` (worker) need ``enquiry.capture``, which
only ``system`` holds. They live in their own registries (``catalog.py``), so no model-driven run
and no signed-in user can call them. Results, events and audit rows carry the reference, codes and
ids, never what the visitor typed.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import Permission
from app.core.text import SKU_PATTERN
from app.models import Enquiry
from app.models.enums import EnquiryStatus, QuoteStatus
from app.services.sales import enquiries, leads
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, ToolSpec

REFERENCE_PATTERN = r"^ENQ-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}$"
EVENT_RECEIVED = "enquiry.received"


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RecordEnquiryArgs(_Args):
    contact_name: Annotated[str, Field(min_length=2, max_length=160)]
    company_name: Annotated[str, Field(min_length=2, max_length=200)]
    email: Annotated[str, Field(min_length=5, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")]
    phone: Annotated[str | None, Field(max_length=32)] = None
    message: Annotated[str, Field(max_length=2000)] = ""
    product_sku: Annotated[str, Field(pattern=SKU_PATTERN)]
    quantity: Annotated[int, Field(gt=0, le=enquiries.MAX_QUANTITY)]
    # Set by the server, never by the visitor (api/routes/public.py).
    suspicious: bool = False
    hide_identity: bool = False


def _record(ctx: ToolContext, a: RecordEnquiryArgs) -> HandlerResult:
    row = enquiries.record(
        ctx.session, contact_name=a.contact_name, company_name=a.company_name, email=a.email,
        phone=a.phone, message=a.message, product=leads.product_by_sku(ctx.session, a.product_sku),
        quantity=a.quantity, suspicious=a.suspicious, hide_identity=a.hide_identity,
        now=ctx.clock.now())
    if row.status == EnquiryStatus.RECEIVED:
        ctx.emit(EVENT_RECEIVED, "enquiry", row.id, {"reference": row.reference})
    return HandlerResult("enquiry", row.id, {
        "reference": row.reference, "status": row.status, "received_at": row.received_at})


RECORD_ENQUIRY = ToolSpec(
    name="record_enquiry", description="Store an enquiry from the public website form.",
    input_model=RecordEnquiryArgs, permission=Permission.ENQUIRY_CAPTURE, entity_type="enquiry",
    handler=_record,
    private_fields=frozenset({"contact_name", "company_name", "email", "phone", "message"}))


class EnquiryRef(_Args):
    reference: Annotated[str, Field(pattern=REFERENCE_PATTERN)]


def _result(row: Enquiry, out: enquiries.Settled) -> HandlerResult:
    return HandlerResult("enquiry", row.id, {
        "reference": row.reference, "status": out.status, "review_reason": out.review,
        "company_id": row.company_id, "company_created": out.company_created,
        "lead_id": row.lead_id, "quote_number": out.quote.quote_number if out.quote else None})


def _prepare(ctx: ToolContext, a: EnquiryRef) -> HandlerResult:
    row = enquiries.by_reference(ctx.session, a.reference, lock=True)
    out = enquiries.prepare(ctx.session, row, policies=ctx.policies, now=ctx.clock.now(),
                            actor_id=ctx.actor.id)
    ctx.session.flush()
    return _result(row, out)


def _only_a_draft(ctx: ToolContext, a: EnquiryRef, r: HandlerResult) -> list[str]:
    """The promise of the feature, checked before commit: the quote is a draft at list price."""
    row = ctx.session.get_one(Enquiry, r.entity_id, populate_existing=True)
    if row.quote_id is None:
        return []
    quote = enquiries.quote_of(ctx.session, row)
    if quote.status != QuoteStatus.DRAFT or quote.discount_pct != 0:
        return ["the prepared quote is not an undiscounted draft"]
    return []


PREPARE_ENQUIRY = ToolSpec(
    name="prepare_enquiry", description="Match or create the company, qualify the lead and draft "
    "a quote at catalog prices; hold anything uncertain for a person.",
    input_model=EnquiryRef, permission=Permission.ENQUIRY_CAPTURE, entity_type="enquiry",
    handler=_prepare, postconditions=_only_a_draft)


class DecideEnquiryArgs(EnquiryRef):
    decision: Literal["new_company", "existing_company", "close"]
    company_id: Annotated[int | None, Field(gt=0)] = None


def _decide(ctx: ToolContext, a: DecideEnquiryArgs) -> HandlerResult:
    row = enquiries.by_reference(ctx.session, a.reference, lock=True)
    out = enquiries.decide(ctx.session, row, decision=a.decision, company_id=a.company_id,
                           policies=ctx.policies, now=ctx.clock.now(), actor_id=ctx.actor.id)
    ctx.session.flush()
    return _result(row, out)


DECIDE_ENQUIRY = ToolSpec(
    name="decide_enquiry", description="Settle an enquiry the system held: a new company, an "
    "existing company, or close it.",
    input_model=DecideEnquiryArgs, permission=Permission.ENQUIRY_DECIDE, entity_type="enquiry",
    handler=_decide)


class EraseEnquiryArgs(EnquiryRef):
    reason: Annotated[str, Field(min_length=3, max_length=200)]


def _erase(ctx: ToolContext, a: EraseEnquiryArgs) -> HandlerResult:
    row = enquiries.by_reference(ctx.session, a.reference, lock=True)
    enquiries.erase(row, now=ctx.clock.now())
    ctx.session.flush()
    return HandlerResult("enquiry", row.id, {"reference": row.reference, "erased": True,
                                             "reason": a.reason})


ERASE_ENQUIRY = ToolSpec(
    name="erase_enquiry", description="Remove a visitor's personal details from an enquiry.",
    input_model=EraseEnquiryArgs, permission=Permission.USER_MANAGE, entity_type="enquiry",
    handler=_erase)
