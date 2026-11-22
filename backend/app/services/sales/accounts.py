"""Companies, contacts and customers: the account records a business brings with it (Phase 11, P1).

Before Phase 11 these rows were created only as side effects (a lead creates its company, the
first accepted quote creates the customer). A real business starts with an existing customer list,
so they can now be created, edited and imported directly.

Duplicate rules are the ones lead intake uses (``leads``): an exact match on the normalized name or
the domain is the same company; a trigram-similar name is a *possible* duplicate that a person must
confirm (``allow_similar``). Contact emails are unique across the system.

A customer is the billing relationship of one company: payment terms and credit hold. Terms other
than the policy default are a credit decision; the tool layer checks ``customer.credit`` for them.

The company import (one row per contact, as people keep customer lists in spreadsheets) is
all-or-nothing and additive: existing companies are matched and only gain the new contacts or the
customer record; their own details are never changed by an import.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import (
    DuplicateRecordError,
    NotFoundError,
    PossibleDuplicateError,
    ValidationFailedError,
)
from app.core.text import normalize_company_name
from app.models import Company, Contact, Customer
from app.services.sales.leads import similar_companies

PAYMENT_TERMS = (0, 15, 30, 45, 60)            # the customers.payment_terms_set CHECK
MAX_IMPORT_ROWS = 2000
_DOMAIN = re.compile(r"^(?=.{3,253}$)[a-z0-9-]+(\.[a-z0-9-]+)+$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _changed(entity: Any, changes: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in changes.items():
        before = getattr(entity, key)
        if before != value:
            setattr(entity, key, value)
            out[key] = [before, value]
    if not out:
        raise ValidationFailedError("nothing to change: every value is already as requested")
    return out


# --- companies ----------------------------------------------------------------------------------

def get_company(session: Session, company_id: int, *, for_update: bool = False) -> Company:
    company = session.get(Company, company_id, with_for_update=for_update)
    if company is None:
        raise NotFoundError(f"no company {company_id}")
    return company


def _exact_company(session: Session, key: str, domain: str | None) -> Company | None:
    found = session.scalar(select(Company).where(Company.normalized_name == key))
    if found is None and domain:
        found = session.scalar(select(Company).where(Company.domain == domain))
    return found


def create_company(session: Session, *, name: str, domain: str | None, industry: str | None,
                   allow_similar: bool) -> Company:
    key = normalize_company_name(name)
    domain = domain.lower() if domain else None
    exact = _exact_company(session, key, domain)
    if exact is not None:
        raise DuplicateRecordError(f"'{exact.name}' already exists",
                                   extra={"company_id": exact.id})
    similar = similar_companies(session, key)
    if similar and not allow_similar:
        raise PossibleDuplicateError(
            f"'{name}' resembles {', '.join(repr(c.name) for c, _ in similar[:3])}; confirm that "
            "it is a different company",
            extra={"candidates": [{"company_id": c.id, "name": c.name,
                                   "similarity": round(s, 3)} for c, s in similar]})
    company = Company(name=name.strip(), normalized_name=key, domain=domain, industry=industry)
    session.add(company)
    session.flush()
    return company


def update_company(session: Session, *, company_id: int, changes: dict[str, Any]
                   ) -> tuple[Company, dict[str, Any]]:
    company = get_company(session, company_id, for_update=True)
    if "name" in changes:
        changes = {**changes, "name": changes["name"].strip()}
        key = normalize_company_name(changes["name"])
        clash = session.scalar(select(Company.id).where(Company.normalized_name == key,
                                                        Company.id != company.id))
        if clash is not None:
            raise DuplicateRecordError("another company already has that name",
                                       extra={"company_id": clash})
        company.normalized_name = key
    if changes.get("domain"):
        changes = {**changes, "domain": changes["domain"].lower()}
        clash = session.scalar(select(Company.id).where(Company.domain == changes["domain"],
                                                        Company.id != company.id))
        if clash is not None:
            raise DuplicateRecordError("another company already has that domain",
                                       extra={"company_id": clash})
    changed = _changed(company, changes)
    session.flush()
    return company, changed


# --- contacts -----------------------------------------------------------------------------------

def get_contact(session: Session, contact_id: int, *, for_update: bool = False) -> Contact:
    contact = session.get(Contact, contact_id, with_for_update=for_update)
    if contact is None:
        raise NotFoundError(f"no contact {contact_id}")
    return contact


def create_contact(session: Session, *, company_id: int, full_name: str, email: str,
                   phone: str | None, title: str | None) -> Contact:
    get_company(session, company_id)
    email = email.lower()
    existing = session.scalar(select(Contact).where(Contact.email == email))
    if existing is not None:
        raise DuplicateRecordError("a contact with this email already exists",
                                   extra={"contact_id": existing.id,
                                          "company_id": existing.company_id})
    contact = Contact(company_id=company_id, full_name=full_name.strip(), email=email,
                      phone=phone, title=title)
    session.add(contact)
    session.flush()
    return contact


def update_contact(session: Session, *, contact_id: int, changes: dict[str, Any]
                   ) -> tuple[Contact, dict[str, Any]]:
    contact = get_contact(session, contact_id, for_update=True)
    if changes.get("email"):
        changes = {**changes, "email": changes["email"].lower()}
        clash = session.scalar(select(Contact.id).where(Contact.email == changes["email"],
                                                        Contact.id != contact.id))
        if clash is not None:
            raise DuplicateRecordError("another contact already has this email",
                                       extra={"contact_id": clash})
    changed = _changed(contact, changes)
    session.flush()
    return contact, changed


# --- customers ----------------------------------------------------------------------------------

def get_customer(session: Session, customer_number: str, *, for_update: bool = False) -> Customer:
    query = select(Customer).where(Customer.customer_number == customer_number)
    if for_update:
        query = query.with_for_update()
    customer = session.scalar(query)
    if customer is None:
        raise NotFoundError(f"no customer {customer_number}")
    return customer


def _check_billing_contact(session: Session, company_id: int, contact_id: int | None) -> None:
    if contact_id is None:
        return
    contact = get_contact(session, contact_id)
    if contact.company_id != company_id:
        raise ValidationFailedError("the billing contact must belong to the same company")


def create_customer(session: Session, *, company_id: int, payment_terms_days: int,
                    billing_contact_id: int | None) -> Customer:
    get_company(session, company_id)
    existing = session.scalar(select(Customer).where(Customer.company_id == company_id))
    if existing is not None:
        raise DuplicateRecordError(f"this company is already customer {existing.customer_number}",
                                   extra={"customer_number": existing.customer_number})
    if payment_terms_days not in PAYMENT_TERMS:
        raise ValidationFailedError(f"payment terms must be one of {PAYMENT_TERMS} days")
    _check_billing_contact(session, company_id, billing_contact_id)
    customer = Customer(company_id=company_id, payment_terms_days=payment_terms_days,
                        billing_contact_id=billing_contact_id)
    session.add(customer)
    session.flush()
    session.refresh(customer, ["customer_number"])
    return customer


def update_customer(session: Session, *, customer_number: str, changes: dict[str, Any]
                    ) -> tuple[Customer, dict[str, Any]]:
    customer = get_customer(session, customer_number, for_update=True)
    if "payment_terms_days" in changes and changes["payment_terms_days"] not in PAYMENT_TERMS:
        raise ValidationFailedError(f"payment terms must be one of {PAYMENT_TERMS} days")
    if "billing_contact_id" in changes:
        _check_billing_contact(session, customer.company_id, changes["billing_contact_id"])
    changed = _changed(customer, changes)
    session.flush()
    return customer, changed


# --- import -------------------------------------------------------------------------------------

@dataclass
class CompanyPlan:
    """One company of the import, with every row that mentions it."""

    name: str
    key: str
    rows: list[int]
    domain: str | None = None
    industry: str | None = None
    existing_id: int | None = None
    contacts: list[dict[str, Any]] = field(default_factory=list)
    customer: bool = False
    terms: int | None = None


@dataclass
class RowVerdict:
    row: int
    key: str
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


_YES = {"yes", "y", "true", "1"}
_NO = {"no", "n", "false", "0", ""}


def plan_company_import(session: Session, rows: list[dict[str, Any]], *, default_terms: int,
                        may_set_terms: bool, allow_similar: bool
                        ) -> tuple[list[RowVerdict], list[CompanyPlan]]:
    """Check every row and group rows into companies, without writing anything."""
    verdicts: list[RowVerdict] = []
    plans: dict[str, CompanyPlan] = {}
    emails_seen: dict[str, int] = {}
    for i, raw in enumerate(rows, start=1):
        name = _clean(raw.get("company_name")) or ""
        v = RowVerdict(row=i, key=name or "(no company name)")
        verdicts.append(v)
        if not 2 <= len(name) <= 200:
            v.errors.append("company_name must be 2-200 characters")
            continue
        key = normalize_company_name(name)
        plan = plans.setdefault(key, CompanyPlan(name=name, key=key, rows=[]))
        plan.rows.append(i)
        domain = (_clean(raw.get("domain")) or "").lower() or None
        if domain is not None:
            if not _DOMAIN.match(domain):
                v.errors.append(f"domain is not a domain name: {domain!r}")
            elif plan.domain not in (None, domain):
                v.errors.append(f"domain differs from row {plan.rows[0]} ({plan.domain})")
            else:
                plan.domain = domain
        industry = _clean(raw.get("industry"))
        if industry is not None:
            if len(industry) > 80:
                v.errors.append("industry must be at most 80 characters")
            plan.industry = plan.industry or industry
        flag = (_clean(raw.get("customer")) or "").lower()
        if flag in _YES:
            plan.customer = True
        elif flag not in _NO:
            v.errors.append("customer must be yes or no")
        terms_raw = _clean(raw.get("payment_terms_days"))
        if terms_raw is not None:
            if not terms_raw.isdigit() or int(terms_raw) not in PAYMENT_TERMS:
                v.errors.append(f"payment_terms_days must be one of {PAYMENT_TERMS}")
            elif plan.terms not in (None, int(terms_raw)):
                v.errors.append(f"payment_terms_days differs from row {plan.rows[0]}")
            else:
                plan.terms = int(terms_raw)
                if plan.terms != default_terms and not may_set_terms:
                    v.errors.append(f"terms other than the default ({default_terms} days) need "
                                    "the customer.credit permission")
        email = (_clean(raw.get("contact_email")) or "").lower()
        contact_name = _clean(raw.get("contact_name"))
        if email or contact_name:
            if not _EMAIL.match(email) or len(email) > 254:
                v.errors.append("contact_email is missing or not an email address")
            elif email in emails_seen:
                v.errors.append(f"contact_email repeats row {emails_seen[email]}")
            else:
                emails_seen[email] = i
                phone, title = _clean(raw.get("contact_phone")), _clean(raw.get("contact_title"))
                if phone is not None and len(phone) > 32:
                    v.errors.append("contact_phone must be at most 32 characters")
                if title is not None and len(title) > 120:
                    v.errors.append("contact_title must be at most 120 characters")
                plan.contacts.append({"row": i, "email": email, "phone": phone, "title": title,
                                      "full_name": (contact_name or email)[:160]})
    by_row = {v.row: v for v in verdicts}
    existing_emails: dict[str, int] = {email: company_id for email, company_id in session.execute(
        select(Contact.email, Contact.company_id).where(Contact.email.in_(emails_seen))).all()}
    for plan in plans.values():
        first = by_row[plan.rows[0]]
        exact = _exact_company(session, plan.key, plan.domain)
        if exact is not None:
            plan.existing_id = exact.id
            customer = session.scalar(select(Customer).where(Customer.company_id == exact.id))
            if customer is not None:
                plan.customer = False            # already a customer: nothing to create
        else:
            similar = similar_companies(session, plan.key)
            if similar and not allow_similar:
                first.errors.append(
                    "resembles existing " + ", ".join(repr(c.name) for c, _ in similar[:3])
                    + "; confirm the import with 'these are different companies'")
        for contact in plan.contacts:
            owner = existing_emails.get(contact["email"])
            if owner is not None and owner != plan.existing_id:
                by_row[contact["row"]].errors.append(
                    "contact_email already belongs to a contact of another company")
            contact["exists"] = owner is not None and owner == plan.existing_id
    return verdicts, list(plans.values())


@dataclass(frozen=True)
class ImportResult:
    companies_created: int
    contacts_created: int
    customers_created: list[str]
    company_ids: list[int]


def import_companies(session: Session, rows: list[dict[str, Any]], *, default_terms: int,
                     may_set_terms: bool, allow_similar: bool) -> ImportResult:
    verdicts, plans = plan_company_import(session, rows, default_terms=default_terms,
                                          may_set_terms=may_set_terms,
                                          allow_similar=allow_similar)
    bad = [v for v in verdicts if not v.ok]
    if bad:
        raise ValidationFailedError(
            f"{len(bad)} of {len(rows)} rows have problems; nothing was imported",
            extra={"errors": [{"row": v.row, "key": v.key, "errors": v.errors} for v in bad]})
    created_companies = created_contacts = 0
    customers: list[str] = []
    ids: list[int] = []
    for plan in plans:
        if plan.existing_id is None:
            company = Company(name=plan.name, normalized_name=plan.key, domain=plan.domain,
                              industry=plan.industry)
            session.add(company)
            session.flush()
            created_companies += 1
        else:
            company = get_company(session, plan.existing_id)
        ids.append(company.id)
        first_contact: int | None = None
        for c in plan.contacts:
            if c["exists"]:
                continue
            contact = Contact(company_id=company.id, full_name=c["full_name"], email=c["email"],
                              phone=c["phone"], title=c["title"])
            session.add(contact)
            session.flush()
            created_contacts += 1
            first_contact = first_contact or contact.id
        if plan.customer:
            customer = create_customer(session, company_id=company.id,
                                       payment_terms_days=plan.terms or default_terms,
                                       billing_contact_id=first_contact)
            customers.append(customer.customer_number)
    return ImportResult(created_companies, created_contacts, customers, ids)
