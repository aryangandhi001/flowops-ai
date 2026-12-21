"""Master data (Phase 11, gap P1): the catalog, companies, contacts and customers, plus search.

Reads are plain queries. Every write is a direct action: it runs one human-only tool through the
ToolExecutor (``tools/master_data_tools.py``), exactly like the other direct actions. Imports take
the spreadsheet as CSV text: ``.../import/preview`` checks every row and writes nothing;
``.../import`` runs the import tool, which writes every row or none.

Lists here are alphabetical (SKU, company name) because people browse a catalog and a customer
list by name; the cursor is the last key of the previous page.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Nullable, Select, func, or_, select
from sqlalchemy.orm import Session

from app.api import csv_import
from app.api.deps import ClockDep, CurrentUser, SessionDep, UnitSessionDep, require_permission
from app.api.routes.actions import TYPED, DirectExecutorDep, JsonBody, _act
from app.core.errors import NotFoundError
from app.core.security import Permission, has_permission
from app.models import (
    Company,
    Contact,
    Customer,
    Invoice,
    Lead,
    Opportunity,
    Order,
    Product,
    Quote,
    RefundRequest,
    SupportTicket,
    User,
)
from app.policies.engine import load_active_policies
from app.schemas.views import (
    CompanyDetail,
    CompanyRow,
    ContactRow,
    CustomerInfo,
    ImportPreview,
    ImportProblem,
    ImportRequest,
    InvoiceRow,
    LeadRow,
    OrderRow,
    Page,
    ProductRow,
    QuoteRow,
    SearchHit,
    TicketRow,
)
from app.services.catalog import products
from app.services.finance import opening_balances
from app.services.finance.payments import invoice_outstanding
from app.services.privacy.erasure import erase_contact as _erase_contact
from app.services.sales import accounts

router = APIRouter(tags=["master data"])
Limit = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[str | None, Query(max_length=200)]
Search = Annotated[str | None, Query(max_length=100)]
RECENT = 10


def _cols(entity: Any) -> dict[str, Any]:
    return {c.key: getattr(entity, c.key) for c in entity.__table__.columns}


def _like(q: str) -> str:
    return "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# --- catalog ------------------------------------------------------------------------------------

@router.get("/catalog/products", response_model=Page[ProductRow],
            dependencies=[Depends(require_permission(Permission.SALES_READ))])
def list_products(session: SessionDep, q: Search = None, active: bool | None = None,
                  limit: Limit = 50, cursor: Cursor = None) -> Page[ProductRow]:
    query = select(Product)
    if q and q.strip():
        query = query.where(or_(Product.sku.ilike(_like(q)), Product.name.ilike(_like(q))))
    if active is not None:
        query = query.where(Product.is_active.is_(active))
    if cursor:
        query = query.where(Product.sku > cursor)
    rows = session.scalars(query.order_by(Product.sku).limit(limit + 1)).all()
    more = len(rows) > limit
    return Page[ProductRow](items=[ProductRow.model_validate(p) for p in rows[:limit]],
                            next_cursor=rows[limit - 1].sku if more else None)


@router.post("/catalog/products", **TYPED)
def create_product(request: Request, body: JsonBody, session: UnitSessionDep, user: CurrentUser,
                   clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "create_product", body,
                f"add product {body.get('sku', '')}".strip())


@router.patch("/catalog/products/{sku}", **TYPED)
def update_product(sku: str, request: Request, body: JsonBody, session: UnitSessionDep,
                   user: CurrentUser, clock: ClockDep,
                   executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "update_product",
                {**body, "sku": sku}, f"edit product {sku}")


# --- companies, contacts, customers -------------------------------------------------------------

def _company_query() -> Select[Company, Customer | None, int]:
    contacts = (select(func.count(Contact.id)).where(Contact.company_id == Company.id)
                .correlate(Company).scalar_subquery())
    return (select(Company, Nullable(Customer), contacts)
            .outerjoin(Customer, Customer.company_id == Company.id))


def _company_row(company: Company, customer: Customer | None, contact_count: int) -> CompanyRow:
    return CompanyRow(id=company.id, name=company.name, domain=company.domain,
                      industry=company.industry,
                      customer_number=customer.customer_number if customer else None,
                      payment_terms_days=customer.payment_terms_days if customer else None,
                      credit_hold=customer.credit_hold if customer else None,
                      contact_count=contact_count, created_at=company.created_at)


@router.get("/companies", response_model=Page[CompanyRow],
            dependencies=[Depends(require_permission(Permission.SALES_READ))])
def list_companies(session: SessionDep, q: Search = None, customers_only: bool = False,
                   limit: Limit = 50, cursor: Cursor = None) -> Page[CompanyRow]:
    query = _company_query()
    if q and q.strip():
        query = query.where(or_(Company.name.ilike(_like(q)), Company.domain.ilike(_like(q)),
                                Customer.customer_number.ilike(_like(q))))
    if customers_only:
        query = query.where(Customer.id.is_not(None))
    if cursor:
        query = query.where(Company.normalized_name > cursor)
    rows = session.execute(query.order_by(Company.normalized_name).limit(limit + 1)).all()
    more = len(rows) > limit
    return Page[CompanyRow](items=[_company_row(*r) for r in rows[:limit]],
                            next_cursor=rows[limit - 1][0].normalized_name if more else None)


@router.get("/companies/{company_id}", response_model=CompanyDetail,
            dependencies=[Depends(require_permission(Permission.SALES_READ))])
def get_company(company_id: int, session: SessionDep, user: CurrentUser) -> CompanyDetail:
    found = session.execute(_company_query().where(Company.id == company_id)).first()
    if found is None:
        raise NotFoundError(f"no company {company_id}")
    company, customer, contact_count = found
    contacts = session.scalars(select(Contact).where(Contact.company_id == company.id)
                               .order_by(Contact.full_name)).all()
    leads = session.execute(
        select(Lead, Product.sku).outerjoin(Product, Lead.product_id == Product.id)
        .where(Lead.company_id == company.id).order_by(Lead.id.desc()).limit(RECENT)).all()
    quotes = session.scalars(
        select(Quote).join(Opportunity, Quote.opportunity_id == Opportunity.id)
        .where(Opportunity.company_id == company.id).order_by(Quote.id.desc())
        .limit(RECENT)).all()
    orders: list[OrderRow] = []
    invoices: list[InvoiceRow] = []
    tickets: list[TicketRow] = []
    if customer is not None:
        number = customer.customer_number
        if has_permission(user.role, Permission.ORDERS_READ):
            orders = [OrderRow.model_validate({**_cols(o), "customer_number": number,
                                               "company": company.name})
                      for o in session.scalars(select(Order).where(Order.customer_id == customer.id)
                                               .order_by(Order.id.desc()).limit(RECENT))]
        if has_permission(user.role, Permission.FINANCE_READ):
            invoices = [InvoiceRow.model_validate(
                {**_cols(i), "order_number": on, "customer_number": number,
                 "company": company.name, "outstanding": invoice_outstanding(i)})
                for i, on in session.execute(
                    select(Invoice, Order.order_number)
                    .outerjoin(Order, Invoice.order_id == Order.id)
                    .where(Invoice.customer_id == customer.id).order_by(Invoice.id.desc())
                    .limit(RECENT))]
        if has_permission(user.role, Permission.SUPPORT_READ):
            tickets = [TicketRow.model_validate({**_cols(t), "customer_number": number,
                                                 "order_number": on})
                       for t, on in session.execute(
                           select(SupportTicket, Order.order_number)
                           .outerjoin(Order, SupportTicket.order_id == Order.id)
                           .where(SupportTicket.customer_id == customer.id)
                           .order_by(SupportTicket.id.desc()).limit(RECENT))]
    row = _company_row(company, customer, contact_count)
    return CompanyDetail(
        **row.model_dump(),
        contacts=[ContactRow.model_validate(c) for c in contacts],
        customer=CustomerInfo.model_validate(customer) if customer else None,
        leads=[LeadRow.model_validate({**_cols(lead), "company": company.name,
                                       "product_sku": sku}) for lead, sku in leads],
        quotes=[QuoteRow.model_validate({**_cols(qt), "company": company.name})
                for qt in quotes],
        orders=orders, invoices=invoices, tickets=tickets)


@router.post("/companies", **TYPED)
def create_company(request: Request, body: JsonBody, session: UnitSessionDep, user: CurrentUser,
                   clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "create_company", body,
                f"add company {body.get('name', '')}".strip())


@router.patch("/companies/{company_id}", **TYPED)
def update_company(company_id: int, request: Request, body: JsonBody, session: UnitSessionDep,
                   user: CurrentUser, clock: ClockDep,
                   executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "update_company",
                {**body, "company_id": company_id}, f"edit company {company_id}")


@router.post("/companies/{company_id}/contacts", **TYPED)
def create_contact(company_id: int, request: Request, body: JsonBody, session: UnitSessionDep,
                   user: CurrentUser, clock: ClockDep,
                   executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "create_contact",
                {**body, "company_id": company_id}, f"add contact to company {company_id}")


@router.patch("/contacts/{contact_id}", **TYPED)
def update_contact(contact_id: int, request: Request, body: JsonBody, session: UnitSessionDep,
                   user: CurrentUser, clock: ClockDep,
                   executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "update_contact",
                {**body, "contact_id": contact_id}, f"edit contact {contact_id}")


class EraseContactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=5, max_length=500)
    confirm_name: str = Field(min_length=1, max_length=160)


class ErasedContact(BaseModel):
    contact: ContactRow
    scrubbed: dict[str, int] = Field(description="values replaced, per table.column")


@router.post("/contacts/{contact_id}/erase", response_model=ErasedContact)
def erase_contact(contact_id: int, body: EraseContactRequest, session: UnitSessionDep,
                  clock: ClockDep,
                  admin: Annotated[User, Depends(require_permission(Permission.USER_MANAGE))]
                  ) -> ErasedContact:
    """Erase a contact's personal data on request (admins; DPDP). Irreversible; audited."""
    scrubbed = _erase_contact(session, actor=admin, contact_id=contact_id, reason=body.reason,
                              confirm_name=body.confirm_name, clock=clock)
    session.commit()
    contact = session.get_one(Contact, contact_id)
    return ErasedContact(contact=ContactRow.model_validate(contact), scrubbed=scrubbed)


@router.post("/companies/{company_id}/customer", **TYPED)
def create_customer(company_id: int, request: Request, body: JsonBody, session: UnitSessionDep,
                    user: CurrentUser, clock: ClockDep,
                    executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "create_customer",
                {**body, "company_id": company_id}, f"make company {company_id} a customer")


@router.patch("/customers/{customer_number}", **TYPED)
def update_customer(customer_number: str, request: Request, body: JsonBody,
                    session: UnitSessionDep, user: CurrentUser, clock: ClockDep,
                    executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "update_customer",
                {**body, "customer_number": customer_number}, f"edit customer {customer_number}")


# --- imports ------------------------------------------------------------------------------------

def _problems(verdicts: list[Any]) -> list[ImportProblem]:
    return [ImportProblem(row=v.row, key=v.key, errors=v.errors) for v in verdicts if v.errors]


@router.post("/catalog/products/import/preview", response_model=ImportPreview)
def preview_product_import(body: ImportRequest, session: SessionDep,
                           _user: Annotated[User, Depends(require_permission(
                               Permission.CATALOG_MANAGE))]) -> ImportPreview:
    rows = csv_import.parse(body.csv, allowed=csv_import.PRODUCT_COLUMNS,
                            required=csv_import.PRODUCT_REQUIRED,
                            max_rows=products.MAX_IMPORT_ROWS)
    verdicts = products.plan_import(session, rows)
    problems = _problems(verdicts)
    return ImportPreview(kind="products", rows=len(rows), valid=len(rows) - len(problems),
                         problems=problems, summary={"products_new": len(rows)})


@router.post("/catalog/products/import", **TYPED)
def import_products(body: ImportRequest, request: Request, session: UnitSessionDep,
                    user: CurrentUser, clock: ClockDep,
                    executor: DirectExecutorDep) -> JSONResponse:
    rows = csv_import.parse(body.csv, allowed=csv_import.PRODUCT_COLUMNS,
                            required=csv_import.PRODUCT_REQUIRED,
                            max_rows=products.MAX_IMPORT_ROWS)
    return _act(request, session, user, clock, executor, "import_products", {"rows": rows},
                f"import {len(rows)} products")


def _company_rows(body: ImportRequest) -> list[dict[str, str | None]]:
    return csv_import.parse(body.csv, allowed=csv_import.COMPANY_COLUMNS,
                            required=csv_import.COMPANY_REQUIRED,
                            max_rows=accounts.MAX_IMPORT_ROWS)


@router.post("/companies/import/preview", response_model=ImportPreview)
def preview_company_import(body: ImportRequest, session: SessionDep,
                           user: Annotated[User, Depends(require_permission(
                               Permission.CUSTOMER_MANAGE))]) -> ImportPreview:
    rows = _company_rows(body)
    policies = load_active_policies(session)
    verdicts, plans = accounts.plan_company_import(
        session, rows, default_terms=int(policies.get("finance.default_payment_terms_days")),
        may_set_terms=has_permission(user.role, Permission.CUSTOMER_CREDIT),
        allow_similar=body.allow_similar)
    problems = _problems(verdicts)
    return ImportPreview(
        kind="companies", rows=len(rows), valid=len(rows) - len(problems), problems=problems,
        summary={"companies_new": sum(p.existing_id is None for p in plans),
                 "companies_existing": sum(p.existing_id is not None for p in plans),
                 "contacts_new": sum(not c.get("exists") for p in plans for c in p.contacts),
                 "customers_new": sum(p.customer for p in plans)})


@router.post("/companies/import", **TYPED)
def import_companies(body: ImportRequest, request: Request, session: UnitSessionDep,
                     user: CurrentUser, clock: ClockDep,
                     executor: DirectExecutorDep) -> JSONResponse:
    rows = _company_rows(body)
    return _act(request, session, user, clock, executor, "import_companies",
                {"rows": rows, "allow_similar": body.allow_similar},
                f"import {len(rows)} company rows")


def _opening_rows(body: ImportRequest) -> list[dict[str, str | None]]:
    return csv_import.parse(body.csv, allowed=csv_import.OPENING_COLUMNS,
                            required=csv_import.OPENING_REQUIRED,
                            max_rows=opening_balances.MAX_IMPORT_ROWS)


@router.post("/finance/invoices/import/preview", response_model=ImportPreview)
def preview_opening_invoices(body: ImportRequest, session: SessionDep,
                             _user: Annotated[User, Depends(require_permission(
                                 Permission.CUSTOMER_CREDIT))]) -> ImportPreview:
    """Opening balances (Phase 13): check a CSV of invoices still open in the accounting
    software; writes nothing."""
    rows = _opening_rows(body)
    verdicts = opening_balances.plan_import(session, rows)
    problems = _problems(verdicts)
    to_collect = sum((v.plan["to_collect"] for v in verdicts if v.ok), start=0)
    return ImportPreview(kind="opening_invoices", rows=len(rows), valid=len(rows) - len(problems),
                         problems=problems,
                         summary={"invoices_new": len(rows) - len(problems),
                                  "to_collect_rupees": int(to_collect)})


@router.post("/finance/invoices/import", **TYPED)
def import_opening_invoices(body: ImportRequest, request: Request, session: UnitSessionDep,
                            user: CurrentUser, clock: ClockDep,
                            executor: DirectExecutorDep) -> JSONResponse:
    rows = _opening_rows(body)
    return _act(request, session, user, clock, executor, "import_opening_invoices",
                {"rows": rows}, f"import {len(rows)} opening balances")


# --- search -------------------------------------------------------------------------------------

def _hits[*Ts](session: Session, query: Select[*Ts], make: Any) -> list[SearchHit]:
    return [make(r) for r in session.execute(query.limit(5)).all()]


@router.get("/search", response_model=list[SearchHit])
def search(session: SessionDep, user: CurrentUser,
           q: Annotated[str, Query(min_length=2, max_length=100)]) -> list[SearchHit]:
    """One box for everything a person may read: companies, products, quotes, orders, tickets,
    invoices, refunds. Each kind is included only for a role with that read permission."""
    like = _like(q)
    out: list[SearchHit] = []
    if has_permission(user.role, Permission.SALES_READ):
        out += _hits(session, select(Company.id, Company.name, Customer.customer_number)
                     .outerjoin(Customer, Customer.company_id == Company.id)
                     .where(or_(Company.name.ilike(like), Company.domain.ilike(like),
                                Customer.customer_number.ilike(like)))
                     .order_by(Company.normalized_name),
                     lambda r: SearchHit(kind="company", key=str(r[0]), label=r[1],
                                         detail=r[2]))
        out += _hits(session, select(Product.sku, Product.name)
                     .where(or_(Product.sku.ilike(like), Product.name.ilike(like)))
                     .order_by(Product.sku),
                     lambda r: SearchHit(kind="product", key=r[0], label=r[1], detail=r[0]))
        out += _hits(session, select(Quote.quote_number, Company.name, Quote.status)
                     .join(Opportunity, Quote.opportunity_id == Opportunity.id)
                     .join(Company, Opportunity.company_id == Company.id)
                     .where(Quote.quote_number.ilike(like)).order_by(Quote.id.desc()),
                     lambda r: SearchHit(kind="quote", key=r[0], label=r[0],
                                         detail=f"{r[1]} · {r[2]}"))
    if has_permission(user.role, Permission.ORDERS_READ):
        out += _hits(session, select(Order.order_number, Company.name, Order.status)
                     .join(Customer, Order.customer_id == Customer.id)
                     .join(Company, Customer.company_id == Company.id)
                     .where(Order.order_number.ilike(like)).order_by(Order.id.desc()),
                     lambda r: SearchHit(kind="order", key=r[0], label=r[0],
                                         detail=f"{r[1]} · {r[2]}"))
    if has_permission(user.role, Permission.SUPPORT_READ):
        out += _hits(session, select(SupportTicket.ticket_number, SupportTicket.subject,
                                     SupportTicket.status)
                     .where(or_(SupportTicket.ticket_number.ilike(like),
                                SupportTicket.subject.ilike(like)))
                     .order_by(SupportTicket.id.desc()),
                     lambda r: SearchHit(kind="ticket", key=r[0], label=f"{r[0]} · {r[1]}",
                                         detail=r[2]))
    if has_permission(user.role, Permission.FINANCE_READ):
        out += _hits(session, select(Invoice.invoice_number, Company.name, Invoice.status)
                     .join(Customer, Invoice.customer_id == Customer.id)
                     .join(Company, Customer.company_id == Company.id)
                     .where(Invoice.invoice_number.ilike(like)).order_by(Invoice.id.desc()),
                     lambda r: SearchHit(kind="invoice", key=r[0], label=r[0],
                                         detail=f"{r[1]} · {r[2]}"))
        out += _hits(session, select(RefundRequest.refund_number, RefundRequest.status)
                     .where(RefundRequest.refund_number.ilike(like))
                     .order_by(RefundRequest.id.desc()),
                     lambda r: SearchHit(kind="refund", key=r[0], label=r[0], detail=r[1]))
    return out
