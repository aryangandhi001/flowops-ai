"""Website enquiries: from an anonymous form to a lead and a **draft** quote (Phase 14).

Two steps, on purpose:

1. :func:`record` runs inside the public request and only stores what was typed. It looks nothing
   up, so neither the answer nor its timing can tell a visitor whether a company, contact or lead
   already exists.
2. :func:`prepare` runs later in the worker as the ``system`` principal and applies the same rules
   a sales rep works under: the duplicate checks of ``leads.py``, the qualification score and
   catalog prices with the active GST policy, at a discount of zero.

Everything typed is an unverified claim. A stranger can name any company, so an existing company is
linked automatically only when the sender's email domain is the one staff recorded for it, or when
the sender is already its contact. Every other match waits for a person (:class:`EnquiryReview`),
and :func:`decide` is how that person settles it. A quote made here is always a ``draft``: issuing
it needs ``quote.create``, which the system does not have.
"""

import datetime as dt
import secrets
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import (
    ConflictError,
    DuplicateRecordError,
    NotFoundError,
    ValidationFailedError,
)
from app.core.text import normalize_company_name
from app.models import Company, Contact, Enquiry, Product, Quote
from app.models.enums import EnquiryReview, EnquiryStatus
from app.policies import engine as pe
from app.services.sales import leads, opportunities
from app.services.sales.states import ENQUIRY

LEAD_SOURCE = "website"
MAX_QUANTITY = 10_000              # above this a person talks to the visitor first
CLEARED = "[erased]"
# Crockford base 32: no I, L, O or U, so a reference survives being read out on the phone.
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


@dataclass(frozen=True)
class Settled:
    """What became of an enquiry (ids and codes only: this is stored and audited)."""

    status: EnquiryStatus
    review: EnquiryReview | None = None
    company_created: bool = False
    quote: Quote | None = None


def new_reference() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"ENQ-{raw[:4]}-{raw[4:]}"


def by_reference(session: Session, reference: str, *, lock: bool = False) -> Enquiry:
    query = select(Enquiry).where(Enquiry.reference == reference)
    row = session.scalar(query.with_for_update().execution_options(populate_existing=True)
                         if lock else query)
    if row is None:
        raise NotFoundError(f"enquiry {reference} not found")
    return row


def quote_of(session: Session, enquiry: Enquiry) -> Quote:
    return session.get_one(Quote, enquiry.quote_id, populate_existing=True)


def record(session: Session, *, contact_name: str, company_name: str, email: str,
           phone: str | None, message: str, product: Product, quantity: int, suspicious: bool,
           hide_identity: bool, now: dt.datetime) -> Enquiry:
    row = Enquiry(
        reference=new_reference(), contact_name=contact_name, company_name=company_name,
        email=email.lower(), phone=phone, message=message, product_id=product.id,
        quantity=quantity, hide_identity=hide_identity, received_at=now,
        status=EnquiryStatus.QUARANTINED if suspicious else EnquiryStatus.RECEIVED)
    session.add(row)
    session.flush()
    return row


def _hold(enquiry: Enquiry, reason: EnquiryReview) -> Settled:
    if enquiry.status != EnquiryStatus.NEEDS_REVIEW:
        ENQUIRY.check(enquiry.status, EnquiryStatus.NEEDS_REVIEW)
    enquiry.review_reason = reason               # set together: a CHECK wants a reason
    enquiry.status = EnquiryStatus.NEEDS_REVIEW
    return Settled(EnquiryStatus.NEEDS_REVIEW, reason)


def candidates(session: Session, enquiry: Enquiry) -> list[Company]:
    """Existing companies this enquiry may belong to: a similar name, or the sender's domain."""
    found = {c.id: c for c, _ in leads.similar_companies(
        session, normalize_company_name(enquiry.company_name))}
    if enquiry.email is not None:
        by_domain = session.scalar(select(Company).where(
            Company.domain == enquiry.email.rpartition("@")[2]))
        known = session.scalar(select(Company).join(Contact, Contact.company_id == Company.id)
                               .where(Contact.email == enquiry.email))
        found |= {c.id: c for c in (by_domain, known) if c is not None}
    return list(found.values())


def _match(session: Session, enquiry: Enquiry) -> Company | EnquiryReview | None:
    """The company this enquiry certainly belongs to, a reason to ask a person, or None (new)."""
    key = normalize_company_name(enquiry.company_name)
    if len(key) < 2 or enquiry.email is None:     # e.g. a name in a script the key cannot hold
        return EnquiryReview.COMPANY_UNCLEAR
    # The same person writing again about the same company.
    earlier = session.execute(
        select(Company, Enquiry.company_name).join(Enquiry, Enquiry.company_id == Company.id)
        .where(Enquiry.email == enquiry.email, Enquiry.id != enquiry.id)
        .order_by(Enquiry.id.desc()).limit(20)).all()
    for company, typed_name in earlier:
        if normalize_company_name(typed_name) == key:
            assert isinstance(company, Company)
            return company
    contact = session.scalar(select(Contact).where(Contact.email == enquiry.email))
    if contact is not None:
        company = session.get_one(Company, contact.company_id)
        return company if company.normalized_name == key else EnquiryReview.KNOWN_CONTACT
    domain = enquiry.email.rpartition("@")[2]
    exact = session.scalar(select(Company).where(Company.normalized_name == key))
    if exact is not None:
        return exact if exact.domain == domain else EnquiryReview.EXISTING_COMPANY
    return EnquiryReview.POSSIBLE_DUPLICATE if candidates(session, enquiry) else None


def _draft(session: Session, enquiry: Enquiry, company: Company | None, *,
           policies: pe.PolicySet, now: dt.datetime, actor_id: int) -> Settled:
    """Lead -> qualified -> opportunity -> draft quote, for a new (None) or a known company."""
    product = session.get_one(Product, enquiry.product_id)
    if not product.is_active:
        return _hold(enquiry, EnquiryReview.PRODUCT_UNAVAILABLE)
    created = company is None
    if company is None:
        name = (f"Website visitor {enquiry.reference}" if enquiry.hide_identity
                else enquiry.company_name)
        match = leads.resolve_or_create_company(session, name=name, domain=None, industry=None,
                                                allow_similar=True)
        assert match.company is not None
        if not match.created:
            raise DuplicateRecordError(
                "a company with this name already exists; choose it instead of adding a new one")
        company = match.company
    contact = None if enquiry.hide_identity else leads.contact_for(
        session, company=company, full_name=enquiry.contact_name, email=enquiry.email)
    if contact is not None and contact.phone is None:
        contact.phone = enquiry.phone
    enquiry.company_id = company.id
    try:
        lead = leads.create_lead(session, company=company, contact=contact, product=product,
                                 quantity=enquiry.quantity, budget=None, source=LEAD_SOURCE,
                                 created_by=actor_id)
    except DuplicateRecordError as exc:          # the first enquiry's lead or deal is still open
        enquiry.lead_id = exc.extra["lead_id"]
        return _hold(enquiry, EnquiryReview.OPEN_LEAD)
    enquiry.lead_id = lead.id
    score = pe.qualification_score(
        company_resolved=True, contact_identified=True, product_identified=True,
        quantity=lead.quantity, budget=None, list_value=leads.lead_list_value(session, lead))
    decision = pe.lead_qualification(policies, score=score)
    if not decision.allowed:                     # never disqualify a person automatically
        return _hold(enquiry, EnquiryReview.BELOW_MINIMUM_SCORE)
    opportunities.apply_qualification(lead, score=score, qualified=True, reason=None)
    opportunity = opportunities.convert(session, lead, owner_id=actor_id)
    zero, gst = Decimal(0), policies.get("sales.gst_rate")
    amounts = opportunities.price(session, [(product.sku, enquiry.quantity)],
                                  discount_pct=zero, gst_rate=gst)
    valid_until = now.date() + dt.timedelta(days=policies.get("sales.quote_validity_days"))
    quote = opportunities.create_quote(session, opportunity=opportunity, amounts=amounts,
                                       discount_pct=zero, gst_rate=gst, valid_until=valid_until,
                                       created_by=actor_id)
    ENQUIRY.apply(enquiry, EnquiryStatus.QUOTE_DRAFTED)
    enquiry.review_reason = None
    enquiry.quote_id = quote.id
    return Settled(EnquiryStatus.QUOTE_DRAFTED, None, created, quote)


def prepare(session: Session, enquiry: Enquiry, *, policies: pe.PolicySet, now: dt.datetime,
            actor_id: int) -> Settled:
    """The automatic step. Safe to repeat: an enquiry that already moved on is left alone."""
    if enquiry.status != EnquiryStatus.RECEIVED:
        quote = session.get(Quote, enquiry.quote_id) if enquiry.quote_id else None
        return Settled(enquiry.status, enquiry.review_reason, False, quote)
    match = _match(session, enquiry)
    if isinstance(match, EnquiryReview):
        return _hold(enquiry, match)
    return _draft(session, enquiry, match, policies=policies, now=now, actor_id=actor_id)


def decide(session: Session, enquiry: Enquiry, *, decision: str, company_id: int | None,
           policies: pe.PolicySet, now: dt.datetime, actor_id: int) -> Settled:
    """A person settles a held enquiry: ``new_company``, ``existing_company`` or ``close``."""
    if decision == "close":
        ENQUIRY.apply(enquiry, EnquiryStatus.CLOSED)
        return Settled(EnquiryStatus.CLOSED)
    if enquiry.cleared_at is not None:
        raise ConflictError("this enquiry's details were removed; it can only be closed")
    ENQUIRY.check(enquiry.status, EnquiryStatus.QUOTE_DRAFTED)
    if enquiry.lead_id is not None:
        raise ConflictError("this enquiry already belongs to a lead; continue from the lead")
    if decision == "new_company":
        return _draft(session, enquiry, None, policies=policies, now=now, actor_id=actor_id)
    if company_id is None:
        raise ValidationFailedError("choose the company this enquiry belongs to")
    company = session.get(Company, company_id)
    if company is None:
        raise NotFoundError(f"company {company_id} not found")
    return _draft(session, enquiry, company, policies=policies, now=now, actor_id=actor_id)


def erase(enquiry: Enquiry, *, now: dt.datetime) -> None:
    """Remove the visitor's details (DPDP request). Codes, dates and links stay."""
    if enquiry.cleared_at is not None:
        raise ConflictError("this enquiry's details were already removed")
    enquiry.contact_name = enquiry.company_name = enquiry.message = CLEARED
    enquiry.email = enquiry.phone = None
    enquiry.cleared_at = now
