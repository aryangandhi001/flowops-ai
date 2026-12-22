"""What a demo guest does, kept apart from the other visitors.

Everyone in the demo reads the same leads, tickets and orders, so text one visitor typed must not
turn up there for the next one to read. This executor sits where the ToolExecutor does and changes
two things, for guests only:

* **Typed text is replaced before anything is stored.** ``GUEST_FIELDS`` lists every text argument
  of every tool a guest can reach, either as a reference (it finds an existing record and is not
  kept) or as replaced. A tool that is not listed is refused, and a test fails when a listed tool
  gains a text field that nobody classified. The visitor still sees their own words in their own
  runs, which only they and the admins can open.
* **Guests work on the sample records and on their own**, not on another guest's and not on the
  leads and quotes that came from real website enquiries: those wait for a member of staff.

For every other actor it behaves exactly like the ToolExecutor.
"""

import hashlib
import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.security import Role
from app.core.text import normalize_company_name
from app.models import (
    Company,
    Contact,
    Enquiry,
    Invoice,
    Lead,
    Opportunity,
    Order,
    Quote,
    RefundRequest,
    SupportTicket,
    User,
)
from app.models.enums import TicketCategory
from app.services.sales.leads import similar_companies
from app.tools.executor import ToolExecutor
from app.tools.registry import ToolSpec

HIDDEN = "The text this visitor typed is hidden in the public demo."
REFERENCE, REPLACED = "finds an existing record", "replaced before it is stored"
GUEST_FIELDS: dict[str, dict[str, str]] = {
    "create_lead": {"company_name": REPLACED, "product_sku": REFERENCE,
                    "company_domain": REPLACED, "industry": REPLACED, "contact_name": REPLACED,
                    "contact_email": REPLACED, "source": REPLACED},
    "qualify_lead": {},
    "create_opportunity": {},
    "create_quote": {"lines.product_sku": REFERENCE},
    "issue_quote": {"quote_number": REFERENCE},
    "accept_quote": {"quote_number": REFERENCE},
    "create_ticket": {"subject": REPLACED, "description": REPLACED, "customer_number": REFERENCE,
                      "order_number": REFERENCE},
    "classify_ticket": {"ticket_number": REFERENCE, "order_number": REFERENCE},
    "create_replacement_order": {"ticket_number": REFERENCE},
    "resolve_ticket": {"ticket_number": REFERENCE, "summary": REPLACED},
    "request_refund": {"invoice_number": REFERENCE, "reason_code": REPLACED,
                       "ticket_number": REFERENCE},
    "process_refund": {"refund_number": REFERENCE},
    "settle_refund": {"refund_number": REFERENCE},
    "reject_refund": {"refund_number": REFERENCE},
    "escalate_case": {"entity_type": REPLACED, "entity_id": REPLACED, "summary": REPLACED},
}

_RECORD_ID = re.compile(r"[A-Z]{2,5}-\d{3,12}|\d{1,12}")
_CASE_ABOUT = frozenset({"company", "customer", "invoice", "lead", "opportunity", "order",
                         "payment", "quote", "refund_request", "support_ticket"})
_SUBJECT = re.compile("(?:" + "|".join(c.value.replace("_", " ") for c in TicketCategory)
                      + r"): ORD-\d{4,9}", re.IGNORECASE)
_REASONS = frozenset(c.value for c in TicketCategory)


def _code(*parts: object) -> str:
    text = ":".join(str(p) for p in parts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:6].upper()


def _known_company(session: Session, typed: str) -> str | None:
    key = normalize_company_name(typed)
    return session.scalar(select(Company.name).where(Company.normalized_name == key))


def _made_up_name(typed: str, guest: User) -> str:
    """The same visitor typing the same company gets the same stand-in, so duplicate checks work."""
    return f"Demo Company {_code(guest.id, normalize_company_name(typed) or typed)}"


def _lead(session: Session, a: dict[str, Any], guest: User) -> None:
    typed = a.get("company_name")
    if isinstance(typed, str) and _known_company(session, typed) is None:
        lookalike = similar_companies(session, normalize_company_name(typed))
        # A look-alike is stopped by the tool as a possible duplicate, so nothing is stored.
        if a.get("confirm_new_company") or not lookalike:
            a["company_name"], a["confirm_new_company"] = _made_up_name(typed, guest), True
    a["source"], a["industry"] = "demo", None
    a["company_domain"] = session.scalar(select(Company.domain).where(
        Company.domain == str(a.get("company_domain") or "").lower()))
    a["contact_name"] = None
    email = str(a.get("contact_email") or "").lower()
    if email and session.scalar(select(Contact.id).where(Contact.email == email)) is None:
        a["contact_name"] = "Demo Contact"
        a["contact_email"] = f"contact-{_code(guest.id, email).lower()}@demo.invalid"


def _ticket(session: Session, a: dict[str, Any], guest: User) -> None:
    # The workflow's own subjects ("Damaged item: ORD-1002") hold nothing the visitor wrote.
    if not _SUBJECT.fullmatch(str(a.get("subject"))):
        a["subject"] = "Ticket from a demo visitor"
    a["description"] = HIDDEN


def _resolution(session: Session, a: dict[str, Any], guest: User) -> None:
    a["summary"] = "Settled by the workflow for a demo visitor."


def _refund(session: Session, a: dict[str, Any], guest: User) -> None:
    if a.get("reason_code") not in _REASONS:
        a["reason_code"] = "other"


def _case(session: Session, a: dict[str, Any], guest: User) -> None:
    about, typed = a.get("entity_type"), str(a.get("entity_id"))
    if about not in _CASE_ABOUT:
        a["entity_type"], a["entity_id"] = "request", "unknown"
    elif about == "company":
        lookalike = similar_companies(session, normalize_company_name(typed))
        a["entity_id"] = lookalike[0][0].name[:64] if lookalike else _made_up_name(typed, guest)
    elif not _RECORD_ID.fullmatch(typed):
        a["entity_id"] = "unknown"
    a["summary"] = "Raised by a demo visitor's request; the text stays in their own run."


_REPLACE: dict[str, Callable[[Session, dict[str, Any], User], None]] = {
    "create_lead": _lead, "create_ticket": _ticket, "resolve_ticket": _resolution,
    "request_refund": _refund, "escalate_case": _case}

# Who created the record a reference names (an argument absent here has no owner to respect).
_CREATOR: dict[str, Callable[[Any], Select[tuple[int]]]] = {
    "lead_id": lambda v: select(Lead.created_by).where(Lead.id == v),
    "opportunity_id": lambda v: select(Opportunity.owner_id).where(Opportunity.id == v),
    "quote_number": lambda v: select(Quote.created_by).where(Quote.quote_number == v),
    "order_number": lambda v: select(Order.created_by).where(Order.order_number == v),
    "invoice_number": lambda v: select(Order.created_by).join(
        Invoice, Invoice.order_id == Order.id).where(Invoice.invoice_number == v),
    "refund_number": lambda v: select(RefundRequest.requested_by).where(
        RefundRequest.refund_number == v),
    "ticket_number": lambda v: select(SupportTicket.created_by).where(
        SupportTicket.ticket_number == v),
}


class GuestSafeExecutor(ToolExecutor):
    """The ToolExecutor of the API. Without a guest it is the ToolExecutor."""

    def _incoming(self, session: Session, *, tool: str, args: Any, actor: User) -> Any:
        if actor.role != Role.GUEST or tool not in _REPLACE or not isinstance(args, dict):
            return args
        safe = dict(args)
        _REPLACE[tool](session, safe, actor)
        return safe

    def _refusal(self, session: Session, spec: ToolSpec, parsed: BaseModel,
                 actor: User) -> str | None:
        if actor.role != Role.GUEST:
            return None
        if spec.name not in GUEST_FIELDS:
            return "this is not part of the public demo"
        for name, creator in _CREATOR.items():
            value = getattr(parsed, name, None)
            owner = session.get(User, session.scalar(creator(value)) or 0) if value else None
            if owner is None or owner.id == actor.id:
                continue
            if owner.role == Role.GUEST:
                return "this record belongs to another visitor of the demo"
            if owner.role == Role.SYSTEM:
                return "this came from a website enquiry; a member of staff decides on it"
        company = getattr(parsed, "company_name", None)
        if company is not None and session.scalar(
                select(Enquiry.id).join(Company, Enquiry.company_id == Company.id).where(
                    Company.normalized_name == normalize_company_name(company),
                    Enquiry.hide_identity).limit(1)) is not None:
            return "this company came from a website enquiry; a member of staff decides on it"
        return None
