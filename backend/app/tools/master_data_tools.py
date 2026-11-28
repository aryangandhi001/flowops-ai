"""Human-only tools for master data: products, companies, contacts, customers, imports (Phase 11).

Like the escalation tools, these are **not** in the workflow registry that Configs A, B and C and
the benchmark use (``catalog.default_registry``): no model can change prices or customer terms, and
Config B's prompt is unchanged. They run through the ToolExecutor like every write, so each change
is authorized, idempotent, verified by reading it back, and recorded in the audit chain with what
changed (``{field: [before, after]}``).

Permissions (docs/architecture/05-security-approvals.md §2): ``catalog.manage`` for products,
``customer.manage`` for companies, contacts and customers, and ``customer.credit`` in addition for
payment terms other than the policy default and for credit holds.
"""

from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import ForbiddenError
from app.core.security import Permission, has_permission
from app.core.text import SKU_PATTERN
from app.models import Company, Contact, Customer, Invoice, Product
from app.services.catalog import products
from app.services.finance import opening_balances
from app.services.sales import accounts
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, Postconditions, ToolSpec

DEFAULT_TERMS = "finance.default_payment_terms_days"


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Sku = Annotated[str, Field(pattern=SKU_PATTERN)]
ProductName = Annotated[str, Field(min_length=2, max_length=200)]
Price = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
CompanyName = Annotated[str, Field(min_length=2, max_length=200)]
Domain = Annotated[str, Field(max_length=253, pattern=r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")]
Industry = Annotated[str, Field(min_length=2, max_length=80)]
PersonName = Annotated[str, Field(min_length=2, max_length=160)]
Email = Annotated[str, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
Phone = Annotated[str, Field(min_length=3, max_length=32)]
Title = Annotated[str, Field(min_length=2, max_length=120)]
Terms = Literal[0, 15, 30, 45, 60]
Id = Annotated[int, Field(gt=0)]
Cell = Annotated[str, Field(max_length=500)] | None
ImportRows = Annotated[list[dict[str, Cell]], Field(min_length=1, max_length=2000)]


def _changes(args: BaseModel, *keys: str) -> dict[str, Any]:
    return {k: v for k, v in args.model_dump(exclude=set(keys)).items() if v is not None}


def _row_matches(model: type[Any], fields: tuple[str, ...]) -> Postconditions:
    """Read the row back and compare the fields the handler reported."""
    def check(ctx: ToolContext, _a: object, r: HandlerResult) -> list[str]:
        row = ctx.session.get(model, r.entity_id, populate_existing=True)
        if row is None:
            return [f"{model.__tablename__} {r.entity_id} is missing"]
        problems = []
        for f in fields:
            stored = getattr(row, f)
            stored = f"{stored:.2f}" if isinstance(stored, Decimal) else stored
            if f in r.data and stored != r.data[f]:
                problems.append(f"{f} is {stored!r}, expected {r.data[f]!r}")
        return problems
    return check


# --- products -----------------------------------------------------------------------------------

PRODUCT_FIELDS = ("sku", "name", "unit_price", "is_physical", "is_active")


def _product_data(p: Product) -> dict[str, Any]:
    return {"sku": p.sku, "name": p.name, "unit_price": f"{p.unit_price:.2f}",
            "is_physical": p.is_physical, "is_active": p.is_active}


class CreateProductArgs(_Args):
    sku: Sku
    name: ProductName
    unit_price: Price
    is_physical: bool = False


class UpdateProductArgs(_Args):
    sku: Sku
    name: ProductName | None = None
    unit_price: Price | None = None
    is_physical: bool | None = None
    is_active: bool | None = None


def _create_product(ctx: ToolContext, a: CreateProductArgs) -> HandlerResult:
    p = products.create(ctx.session, sku=a.sku, name=a.name, unit_price=a.unit_price,
                        is_physical=a.is_physical)
    return HandlerResult("product", p.id, _product_data(p))


def _update_product(ctx: ToolContext, a: UpdateProductArgs) -> HandlerResult:
    p, changed = products.update(ctx.session, sku=a.sku, changes=_changes(a, "sku"))
    return HandlerResult("product", p.id, {**_product_data(p), "changes": changed})


CREATE_PRODUCT = ToolSpec(
    name="create_product", description="Add a product to the catalog with its unit price.",
    input_model=CreateProductArgs, permission=Permission.CATALOG_MANAGE, entity_type="product",
    handler=_create_product, postconditions=_row_matches(Product, PRODUCT_FIELDS))

UPDATE_PRODUCT = ToolSpec(
    name="update_product",
    description="Change a product's name, price or physical flag, or (de)activate it. New quotes "
                "use the new price; existing quote and order lines keep theirs.",
    input_model=UpdateProductArgs, permission=Permission.CATALOG_MANAGE, entity_type="product",
    handler=_update_product, postconditions=_row_matches(Product, PRODUCT_FIELDS))


# --- companies and contacts ---------------------------------------------------------------------

COMPANY_FIELDS = ("name", "domain", "industry")
CONTACT_FIELDS = ("company_id", "full_name", "email", "phone", "title")


def _company_data(c: Company) -> dict[str, Any]:
    return {"company_id": c.id, "name": c.name, "domain": c.domain, "industry": c.industry}


def _contact_data(c: Contact) -> dict[str, Any]:
    return {"contact_id": c.id, "company_id": c.company_id, "full_name": c.full_name,
            "email": c.email, "phone": c.phone, "title": c.title}


class CreateCompanyArgs(_Args):
    name: CompanyName
    domain: Domain | None = None
    industry: Industry | None = None
    allow_similar: bool = False          # the person confirmed it is not a near-duplicate


class UpdateCompanyArgs(_Args):
    company_id: Id
    name: CompanyName | None = None
    domain: Domain | None = None
    industry: Industry | None = None


class CreateContactArgs(_Args):
    company_id: Id
    full_name: PersonName
    email: Email
    phone: Phone | None = None
    title: Title | None = None


class UpdateContactArgs(_Args):
    contact_id: Id
    full_name: PersonName | None = None
    email: Email | None = None
    phone: Phone | None = None
    title: Title | None = None


def _create_company(ctx: ToolContext, a: CreateCompanyArgs) -> HandlerResult:
    c = accounts.create_company(ctx.session, name=a.name, domain=a.domain, industry=a.industry,
                                allow_similar=a.allow_similar)
    return HandlerResult("company", c.id, _company_data(c))


def _update_company(ctx: ToolContext, a: UpdateCompanyArgs) -> HandlerResult:
    c, changed = accounts.update_company(ctx.session, company_id=a.company_id,
                                         changes=_changes(a, "company_id"))
    return HandlerResult("company", c.id, {**_company_data(c), "changes": changed})


def _create_contact(ctx: ToolContext, a: CreateContactArgs) -> HandlerResult:
    c = accounts.create_contact(ctx.session, company_id=a.company_id, full_name=a.full_name,
                                email=a.email, phone=a.phone, title=a.title)
    return HandlerResult("contact", c.id, _contact_data(c))


def _update_contact(ctx: ToolContext, a: UpdateContactArgs) -> HandlerResult:
    c, changed = accounts.update_contact(ctx.session, contact_id=a.contact_id,
                                         changes=_changes(a, "contact_id"))
    return HandlerResult("contact", c.id, {**_contact_data(c), "changes": changed})


CREATE_COMPANY = ToolSpec(
    name="create_company",
    description="Add a company. An exact name or domain match is refused as a duplicate; a "
                "similar name needs allow_similar after a person has checked it.",
    input_model=CreateCompanyArgs, permission=Permission.CUSTOMER_MANAGE, entity_type="company",
    handler=_create_company, postconditions=_row_matches(Company, COMPANY_FIELDS))

UPDATE_COMPANY = ToolSpec(
    name="update_company", description="Change a company's name, domain or industry.",
    input_model=UpdateCompanyArgs, permission=Permission.CUSTOMER_MANAGE, entity_type="company",
    handler=_update_company, postconditions=_row_matches(Company, COMPANY_FIELDS))

CREATE_CONTACT = ToolSpec(
    name="create_contact", description="Add a contact person to a company.",
    input_model=CreateContactArgs, permission=Permission.CUSTOMER_MANAGE, entity_type="contact",
    handler=_create_contact, postconditions=_row_matches(Contact, CONTACT_FIELDS))

UPDATE_CONTACT = ToolSpec(
    name="update_contact", description="Change a contact's name, email, phone or title.",
    input_model=UpdateContactArgs, permission=Permission.CUSTOMER_MANAGE, entity_type="contact",
    handler=_update_contact, postconditions=_row_matches(Contact, CONTACT_FIELDS))


# --- customers ----------------------------------------------------------------------------------

CUSTOMER_FIELDS = ("customer_number", "payment_terms_days", "credit_hold", "billing_contact_id")


def _customer_data(c: Customer) -> dict[str, Any]:
    return {"customer_number": c.customer_number, "company_id": c.company_id,
            "payment_terms_days": c.payment_terms_days, "credit_hold": c.credit_hold,
            "billing_contact_id": c.billing_contact_id}


def _require_credit(ctx: ToolContext, what: str) -> None:
    if not has_permission(ctx.actor.role, Permission.CUSTOMER_CREDIT):
        raise ForbiddenError(f"{what} needs the customer.credit permission (finance manager)")


class CreateCustomerArgs(_Args):
    company_id: Id
    payment_terms_days: Terms | None = None      # None: the policy default
    billing_contact_id: Id | None = None


class UpdateCustomerArgs(_Args):
    customer_number: Annotated[str, Field(pattern=r"^CUST-\d{4,9}$")]
    payment_terms_days: Terms | None = None
    credit_hold: bool | None = None
    billing_contact_id: Id | None = None


def _create_customer(ctx: ToolContext, a: CreateCustomerArgs) -> HandlerResult:
    default = int(ctx.policies.get(DEFAULT_TERMS))
    terms = default if a.payment_terms_days is None else a.payment_terms_days
    if terms != default:
        _require_credit(ctx, f"payment terms other than {default} days")
    c = accounts.create_customer(ctx.session, company_id=a.company_id, payment_terms_days=terms,
                                 billing_contact_id=a.billing_contact_id)
    return HandlerResult("customer", c.id, _customer_data(c))


def _update_customer(ctx: ToolContext, a: UpdateCustomerArgs) -> HandlerResult:
    if a.payment_terms_days is not None or a.credit_hold is not None:
        _require_credit(ctx, "changing payment terms or the credit hold")
    c, changed = accounts.update_customer(ctx.session, customer_number=a.customer_number,
                                          changes=_changes(a, "customer_number"))
    return HandlerResult("customer", c.id, {**_customer_data(c), "changes": changed})


CREATE_CUSTOMER = ToolSpec(
    name="create_customer",
    description="Make a company a customer (billing relationship, payment terms).",
    input_model=CreateCustomerArgs, permission=Permission.CUSTOMER_MANAGE, entity_type="customer",
    handler=_create_customer, postconditions=_row_matches(Customer, CUSTOMER_FIELDS))

UPDATE_CUSTOMER = ToolSpec(
    name="update_customer",
    description="Change a customer's billing contact, or (customer.credit) its payment terms or "
                "credit hold.",
    input_model=UpdateCustomerArgs, permission=Permission.CUSTOMER_MANAGE, entity_type="customer",
    handler=_update_customer, postconditions=_row_matches(Customer, CUSTOMER_FIELDS))


# --- imports (all-or-nothing: one tool call, one transaction, one audit row) --------------------

class ImportProductsArgs(_Args):
    rows: ImportRows


class ImportCompaniesArgs(_Args):
    rows: ImportRows
    allow_similar: bool = False


def _import_products(ctx: ToolContext, a: ImportProductsArgs) -> HandlerResult:
    created = products.import_rows(ctx.session, list(a.rows))
    return HandlerResult("import", f"products:{len(created)}",
                         {"kind": "products", "created": len(created),
                          "skus": [p.sku for p in created], "product_ids": [p.id for p in created]})


def _import_companies(ctx: ToolContext, a: ImportCompaniesArgs) -> HandlerResult:
    result = accounts.import_companies(
        ctx.session, list(a.rows), default_terms=int(ctx.policies.get(DEFAULT_TERMS)),
        may_set_terms=has_permission(ctx.actor.role, Permission.CUSTOMER_CREDIT),
        allow_similar=a.allow_similar)
    return HandlerResult("import", f"companies:{len(result.company_ids)}",
                         {"kind": "companies", "companies_created": result.companies_created,
                          "contacts_created": result.contacts_created,
                          "customers_created": result.customers_created,
                          "company_ids": result.company_ids})


class ImportOpeningInvoicesArgs(_Args):
    rows: ImportRows


def _import_opening_invoices(ctx: ToolContext, a: ImportOpeningInvoicesArgs) -> HandlerResult:
    created = opening_balances.import_rows(ctx.session, list(a.rows))
    return HandlerResult("import", f"opening_invoices:{len(created)}",
                         {"kind": "opening_invoices", "created": len(created),
                          "invoice_numbers": [i.invoice_number for i in created],
                          "external_numbers": [i.external_number for i in created],
                          "to_collect": str(sum((i.total_amount for i in created), Decimal(0))),
                          "invoice_ids": [i.id for i in created]})


def _imported(model: type[Any], ids_key: str) -> Postconditions:
    def check(ctx: ToolContext, _a: object, r: HandlerResult) -> list[str]:
        ids = r.data[ids_key]
        missing = [i for i in ids if ctx.session.get(model, i, populate_existing=True) is None]
        return [f"{len(missing)} imported rows are missing"] if missing else []
    return check


IMPORT_PRODUCTS = ToolSpec(
    name="import_products",
    description="Add many products at once from a spreadsheet; nothing is added unless every "
                "row is valid.",
    input_model=ImportProductsArgs, permission=Permission.CATALOG_MANAGE, entity_type="import",
    handler=_import_products, postconditions=_imported(Product, "product_ids"))

IMPORT_COMPANIES = ToolSpec(
    name="import_companies",
    description="Add companies, their contacts and (optionally) customer records from a "
                "spreadsheet, one row per contact; nothing is added unless every row is valid.",
    input_model=ImportCompaniesArgs, permission=Permission.CUSTOMER_MANAGE, entity_type="import",
    handler=_import_companies, postconditions=_imported(Company, "company_ids"))

IMPORT_OPENING_INVOICES = ToolSpec(
    name="import_opening_invoices",
    description="Bring in invoices still open in the accounting software (opening balances), "
                "for the amount left to collect; nothing is added unless every row is valid.",
    input_model=ImportOpeningInvoicesArgs, permission=Permission.CUSTOMER_CREDIT,
    entity_type="import", handler=_import_opening_invoices,
    postconditions=_imported(Invoice, "invoice_ids"))

MASTER_DATA_TOOLS = (CREATE_PRODUCT, UPDATE_PRODUCT, CREATE_COMPANY, UPDATE_COMPANY,
                     CREATE_CONTACT, UPDATE_CONTACT, CREATE_CUSTOMER, UPDATE_CUSTOMER,
                     IMPORT_PRODUCTS, IMPORT_COMPANIES, IMPORT_OPENING_INVOICES)
