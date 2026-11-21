"""Lead intake with duplicate detection (docs/architecture/03-state-machines.md §3.1).

Three layers, from cheapest to most authoritative:

1. **Exact company match** on ``normalized_name`` (``core.text.normalize_company_name``) or on the
   lowercase domain: "ABC Technologies Pvt. Ltd." and "abc technologies" are the same company.
2. **Fuzzy match** with pg_trgm ``similarity()`` over the GIN trigram index: "ABC Tech" is
   *probably* "ABC Technologies". Probable is not certain, so nothing is created; the caller
   escalates ``possible_duplicate`` to a human.
3. **Open-lead uniqueness** in the database (``uq_leads_open_company_product``): even two racing
   requests cannot both create an open lead for the same company and product.

A lead that was already **converted** also blocks a new one while its opportunity is still open
(``prospecting`` or ``quoted``): a resubmitted or "reminder" lead for a deal already in progress
must not open a second lead and a second opportunity. Once that opportunity is won or lost, a new
lead for the same company and product is real new business and is allowed. The open opportunity is
the deterministic meaning of "converted recently": row timestamps use the database clock, not the
request's business time, so a time window would be unreliable.
"""

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import DuplicateRecordError, NotFoundError, PossibleDuplicateError
from app.core.text import normalize_company_name
from app.models import Company, Contact, Lead, Opportunity, Product
from app.models.enums import LeadStatus, OpportunityStage

FUZZY_THRESHOLD = 0.4          # trigram similarity; "abc tech" ~ "abc technologies"
OPEN_LEAD = (LeadStatus.NEW, LeadStatus.QUALIFIED)
OPEN_OPPORTUNITY = (OpportunityStage.PROSPECTING, OpportunityStage.QUOTED)


@dataclass(frozen=True)
class CompanyMatch:
    company: Company | None
    created: bool


def product_by_sku(session: Session, sku: str) -> Product:
    product = session.scalar(select(Product).where(Product.sku == sku, Product.is_active))
    if product is None:
        raise NotFoundError(f"no active product with SKU {sku}")
    return product


def similar_companies(session: Session, key: str, *, exclude_id: int | None = None
                      ) -> list[tuple[Company, float]]:
    score = func.similarity(Company.normalized_name, key)
    query = (select(Company, score).where(score >= FUZZY_THRESHOLD)
             .order_by(score.desc()).limit(5))
    if exclude_id is not None:
        query = query.where(Company.id != exclude_id)
    return [(c, float(s)) for c, s in session.execute(query).all()]


def resolve_or_create_company(session: Session, *, name: str, domain: str | None,
                              industry: str | None, allow_similar: bool) -> CompanyMatch:
    key = normalize_company_name(name)
    domain = domain.lower() if domain else None
    exact = session.scalar(select(Company).where(Company.normalized_name == key))
    if exact is None and domain:
        exact = session.scalar(select(Company).where(Company.domain == domain))
    if exact is not None:
        return CompanyMatch(exact, created=False)
    similar = similar_companies(session, key)
    if similar and not allow_similar:
        raise PossibleDuplicateError(
            f"'{name}' resembles existing companies; a human must confirm",
            extra={"candidates": [{"company_id": c.id, "name": c.name,
                                   "similarity": round(s, 3)} for c, s in similar]})
    company = Company(name=name.strip(), normalized_name=key, domain=domain, industry=industry)
    session.add(company)
    session.flush()
    return CompanyMatch(company, created=True)


def contact_for(session: Session, *, company: Company, full_name: str | None,
                email: str | None) -> Contact | None:
    if not email:
        return None
    email = email.lower()
    existing = session.scalar(select(Contact).where(Contact.email == email))
    if existing is not None:
        return existing if existing.company_id == company.id else None
    contact = Contact(company_id=company.id, full_name=(full_name or email).strip(), email=email)
    session.add(contact)
    session.flush()
    return contact


def create_lead(session: Session, *, company: Company, contact: Contact | None, product: Product,
                quantity: int | None, budget: Decimal | None, source: str,
                created_by: int) -> Lead:
    open_lead = session.scalar(select(Lead).where(
        Lead.company_id == company.id, Lead.product_id == product.id,
        Lead.status.in_(OPEN_LEAD)))
    if open_lead is not None:
        raise DuplicateRecordError(
            f"an open lead already exists for {company.name} and {product.sku}",
            extra={"lead_id": open_lead.id})
    in_progress = session.execute(
        select(Lead.id, Opportunity.id).join(Opportunity, Opportunity.lead_id == Lead.id)
        .where(Lead.company_id == company.id, Lead.product_id == product.id,
               Lead.status == LeadStatus.CONVERTED, Opportunity.stage.in_(OPEN_OPPORTUNITY))
        .limit(1)).first()
    if in_progress is not None:
        raise DuplicateRecordError(
            f"a lead for {company.name} and {product.sku} was already converted and its "
            f"opportunity is still open",
            extra={"lead_id": in_progress[0], "opportunity_id": in_progress[1]})
    lead = Lead(company_id=company.id, contact_id=contact.id if contact else None,
                product_id=product.id, quantity=quantity, budget_amount=budget, source=source,
                status=LeadStatus.NEW, created_by=created_by)
    session.add(lead)
    session.flush()
    return lead


def lead_list_value(session: Session, lead: Lead) -> Decimal | None:
    if lead.quantity is None:
        return None
    product = session.get(Product, lead.product_id)
    assert product is not None
    return product.unit_price * lead.quantity
