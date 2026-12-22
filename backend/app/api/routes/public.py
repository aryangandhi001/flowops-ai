"""The public website form (Phase 14): the only endpoints an anonymous visitor can write to.

Off by default (``FLOWOPS_PUBLIC_ENQUIRIES_ENABLED``); while off, both routes answer 404 as if
they did not exist. The POST stores the enquiry and answers with a reference, and does nothing
else: matching it to a company, creating the lead and drafting the quote happen later in the worker
(``outbox/dispatcher.py``). Every accepted enquiry therefore gets the same answer after the same
work, whether the company is known, new, held for review or set aside as a probable bot.

Layers against abuse, from the outside in: a 16 KB body cap and the CORS allow-list
(``api/public_boundary.py``); a per-IP hourly limit (``api/ratelimit.py``); the strict schema below;
a daily limit for everyone together; the ToolExecutor with a permission that reaches nothing else.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api.actions import execute_direct
from app.api.deps import ClockDep, SettingsDep, UnitSessionDep
from app.api.ratelimit import RateLimiter, limit_reached
from app.core.errors import (
    DependencyUnavailableError,
    NotFoundError,
    ValidationFailedError,
)
from app.models import Product, User
from app.outbox.dispatcher import SYSTEM_EMAIL
from app.schemas.public import (
    PublicCatalog,
    PublicEnquiry,
    PublicEnquiryReceipt,
    PublicProduct,
)
from app.tools.executor import ToolExecutor

THANKS = ("Thank you. Your enquiry is saved under this reference, and a person will review it "
          "before anything is offered or ordered.")


def _enabled(settings: SettingsDep) -> None:
    if not settings.public_enquiries_enabled:
        raise NotFoundError("not found")


router = APIRouter(prefix="/public", tags=["public"], dependencies=[Depends(_enabled)])


@router.get("/catalog", response_model=PublicCatalog)
def public_catalog(session: UnitSessionDep, response: Response) -> PublicCatalog:
    """The products the form offers: active ones, by code and name. No prices or stock."""
    rows = session.execute(select(Product.sku, Product.name).where(Product.is_active)
                           .order_by(Product.name, Product.sku).limit(500))
    response.headers["Cache-Control"] = "public, max-age=300"
    return PublicCatalog(items=[PublicProduct(sku=sku, name=name) for sku, name in rows])


@router.post("/enquiries", response_model=PublicEnquiryReceipt, status_code=202,
             responses={429: {"description": "Too many enquiries; see Retry-After"}})
def create_enquiry(
    body: PublicEnquiry, request: Request, session: UnitSessionDep, settings: SettingsDep,
    clock: ClockDep,
    idempotency_key: Annotated[str | None, Header(
        min_length=8, max_length=100, pattern=r"^[A-Za-z0-9._:-]+$",
        description="A fresh UUID per submission: a retry with the same key and body returns "
                    "the first answer instead of a second enquiry.")] = None) -> Any:
    known = session.scalar(select(Product.id).where(Product.sku == body.product_sku,
                                                    Product.is_active))
    if known is None:
        raise ValidationFailedError("choose a product from the list", extra={"errors": [
            {"loc": ["body", "product_sku"], "msg": "choose a product from the list"}]})
    limiter: RateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    if limiter is not None:
        everyone = limiter.check("enquiries_all", limiter.limits["enquiries_all"])
        if not everyone.allowed:
            return limit_reached(everyone, "the form has reached its limit for today; please try "
                                           "again tomorrow")
    system = session.scalar(select(User).where(User.email == SYSTEM_EMAIL))
    if system is None:
        raise DependencyUnavailableError("the enquiry form is not ready yet")
    done = execute_direct(
        session=session, actor=system, clock=clock,
        executor=ToolExecutor(request.app.state.intake_registry, clock=clock),
        tool="record_enquiry", summary="website enquiry", keep_args=False,
        key=f"enquiry:{idempotency_key}" if idempotency_key else None,
        args={"contact_name": body.name, "company_name": body.company, "email": body.email,
              "phone": body.phone, "message": body.message, "product_sku": body.product_sku,
              "quantity": body.quantity, "suspicious": bool(body.homepage.strip()),
              # On a public demo every visitor reads the leads: the lead and its company are
              # named after the reference, and the sender's details stay in the enquiry.
              "hide_identity": settings.demo_mode})
    stored = done.outcome.get("result")
    if not stored:
        raise DependencyUnavailableError("the enquiry could not be saved; please try again")
    receipt = PublicEnquiryReceipt(reference=stored["reference"], status="received",
                                   message=THANKS, received_at=stored["received_at"])
    return JSONResponse(receipt.model_dump(mode="json"), status_code=202,
                        headers={"Idempotent-Replayed": "true"} if done.replayed else None)
