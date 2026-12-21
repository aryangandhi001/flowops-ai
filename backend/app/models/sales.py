"""Sales entities and the orders they produce: companies → leads → opportunities → quotes →
customers → orders. Specification: docs/architecture/02-data-model.md §3.2."""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.money import CURRENCY
from app.database.base import (
    Base,
    IdPk,
    Percent,
    Rate,
    Timestamps,
    Versioned,
    business_number,
    enum_column,
)
from app.models.enums import (
    EnquiryReview,
    EnquiryStatus,
    LeadStatus,
    OpportunityStage,
    OrderStatus,
    OrderType,
    QuoteStatus,
)

INR_ONLY = f"currency = '{CURRENCY}'"


class Company(IdPk, Timestamps, Base):
    __tablename__ = "companies"

    name: Mapped[str] = mapped_column(String(200))
    # lowercase, punctuation and legal suffixes removed; exact-duplicate key
    normalized_name: Mapped[str] = mapped_column(String(200), unique=True)
    domain: Mapped[str | None] = mapped_column(String(253), unique=True)  # NULLs never collide
    industry: Mapped[str | None] = mapped_column(String(80))

    __table_args__ = (
        CheckConstraint("domain = lower(domain)", name="domain_lowercase"),
        # Trigram index: fast similarity search for *possible* duplicates ("ABC Tech" vs
        # "ABC Technologies"), which are escalated rather than silently created.
        Index("ix_companies_normalized_name_trgm", "normalized_name",
              postgresql_using="gin", postgresql_ops={"normalized_name": "gin_trgm_ops"}),
    )


class Contact(IdPk, Timestamps, Base):
    __tablename__ = "contacts"

    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(254), unique=True)  # PII: redacted in logs/LLM
    phone: Mapped[str | None] = mapped_column(String(32))          # PII
    title: Mapped[str | None] = mapped_column(String(120))
    # Personal data erased on request (Phase 13, migration 0009, flowops_erase_contact).
    erased_at: Mapped[dt.datetime | None]

    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lowercase"),)


class Product(IdPk, Timestamps, Base):
    """The only source of prices. Quote and order lines snapshot ``unit_price``."""

    __tablename__ = "products"

    sku: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    unit_price: Mapped[Decimal]
    is_physical: Mapped[bool] = mapped_column(server_default=false())
    is_active: Mapped[bool] = mapped_column(server_default=true())

    __table_args__ = (CheckConstraint("unit_price > 0", name="unit_price_positive"),)


class Lead(IdPk, Timestamps, Versioned, Base):
    __tablename__ = "leads"

    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[int | None] = mapped_column(Integer)
    budget_amount: Mapped[Decimal | None]
    source: Mapped[str] = mapped_column(String(40))
    status: Mapped[LeadStatus] = enum_column(LeadStatus, "status", default=LeadStatus.NEW)
    qualification_score: Mapped[int | None] = mapped_column(SmallInteger)
    disqualification_reason: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    __table_args__ = (
        CheckConstraint("quantity IS NULL OR quantity > 0", name="quantity_positive"),
        CheckConstraint("budget_amount IS NULL OR budget_amount >= 0", name="budget_nonnegative"),
        CheckConstraint("qualification_score IS NULL OR qualification_score BETWEEN 0 AND 100",
                        name="score_range"),
        # Core duplicate-lead guard: at most one *open* lead per company and product.
        # Enforced by the database, so it holds even when two requests race.
        Index("uq_leads_open_company_product", "company_id", "product_id", unique=True,
              postgresql_where=text("status IN ('new', 'qualified')")),
        Index("ix_leads_status", "status"),
    )


class Opportunity(IdPk, Timestamps, Versioned, Base):
    __tablename__ = "opportunities"

    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), unique=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    stage: Mapped[OpportunityStage] = enum_column(
        OpportunityStage, "stage", default=OpportunityStage.PROSPECTING)
    expected_value: Mapped[Decimal | None]

    __table_args__ = (
        CheckConstraint("expected_value IS NULL OR expected_value >= 0",
                        name="expected_value_nonnegative"),
    )


class Quote(IdPk, Timestamps, Versioned, Base):
    __tablename__ = "quotes"

    quote_number: Mapped[str] = business_number("QT", "quote_number_seq")
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    status: Mapped[QuoteStatus] = enum_column(QuoteStatus, "status", default=QuoteStatus.DRAFT)
    subtotal: Mapped[Decimal]
    discount_pct: Mapped[Decimal] = mapped_column(Percent, server_default=text("0"))
    discount_amount: Mapped[Decimal] = mapped_column(server_default=text("0"))
    tax_rate: Mapped[Decimal] = mapped_column(Rate)
    tax_amount: Mapped[Decimal]
    total: Mapped[Decimal]
    currency: Mapped[str] = mapped_column(String(3), server_default=CURRENCY)
    valid_until: Mapped[dt.date] = mapped_column(Date)
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approval_requests.id"), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))

    __table_args__ = (
        CheckConstraint(INR_ONLY, name="currency_inr"),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint("discount_pct BETWEEN 0 AND 100", name="discount_pct_range"),
        CheckConstraint("tax_rate BETWEEN 0 AND 1", name="tax_rate_range"),
        CheckConstraint("subtotal >= 0 AND discount_amount >= 0 AND tax_amount >= 0 AND total >= 0",
                        name="amounts_nonnegative"),
        CheckConstraint("discount_amount <= subtotal", name="discount_le_subtotal"),
        CheckConstraint("total = subtotal - discount_amount + tax_amount", name="total_arithmetic"),
        UniqueConstraint("opportunity_id", "revision"),
        # One *live* quote per opportunity; older revisions must be superseded first.
        Index("uq_quotes_live_per_opportunity", "opportunity_id", unique=True,
              postgresql_where=text("status IN ('draft', 'pending_approval', 'approved')")),
        Index("ix_quotes_status", "status"),
    )


class QuoteLine(IdPk, Base):
    __tablename__ = "quote_lines"

    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal]      # snapshot of the catalog price at quote time
    line_total: Mapped[Decimal]

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price > 0", name="unit_price_positive"),
        CheckConstraint("line_total = quantity * unit_price", name="line_total_arithmetic"),
        UniqueConstraint("quote_id", "product_id"),
    )


class Customer(IdPk, Timestamps, Versioned, Base):
    """The billing relationship: only companies that buy have terms, credit holds, invoices."""

    __tablename__ = "customers"

    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), unique=True)
    customer_number: Mapped[str] = business_number("CUST", "customer_number_seq")
    billing_contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"), index=True)
    payment_terms_days: Mapped[int] = mapped_column(Integer, server_default=text("30"))
    credit_hold: Mapped[bool] = mapped_column(server_default=false())

    __table_args__ = (
        CheckConstraint("payment_terms_days IN (0, 15, 30, 45, 60)", name="payment_terms_set"),
    )


class Order(IdPk, Timestamps, Versioned, Base):
    __tablename__ = "orders"

    order_number: Mapped[str] = business_number("ORD", "order_number_seq")
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    # Plain UNIQUE is enough: PostgreSQL treats NULLs as distinct, so orders without a quote
    # never collide, while accepting the same quote twice is impossible.
    quote_id: Mapped[int | None] = mapped_column(ForeignKey("quotes.id"), unique=True)
    order_type: Mapped[OrderType] = enum_column(OrderType, "order_type", default=OrderType.STANDARD)
    parent_order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), index=True)
    # Circular FK with support_tickets.order_id: created after both tables exist (use_alter).
    source_ticket_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("support_tickets.id", use_alter=True))
    status: Mapped[OrderStatus] = enum_column(OrderStatus, "status", default=OrderStatus.CREATED)
    subtotal: Mapped[Decimal]
    tax_amount: Mapped[Decimal]
    total_amount: Mapped[Decimal]
    currency: Mapped[str] = mapped_column(String(3), server_default=CURRENCY)
    ordered_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    delivered_at: Mapped[dt.datetime | None]
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))

    __table_args__ = (
        CheckConstraint(INR_ONLY, name="currency_inr"),
        CheckConstraint("subtotal >= 0 AND tax_amount >= 0", name="amounts_nonnegative"),
        CheckConstraint("total_amount = subtotal + tax_amount", name="total_arithmetic"),
        CheckConstraint(
            "order_type <> 'replacement' OR (parent_order_id IS NOT NULL "
            "AND source_ticket_id IS NOT NULL AND total_amount = 0)",
            name="replacement_shape"),
        CheckConstraint(
            "order_type <> 'standard' OR (parent_order_id IS NULL AND total_amount > 0)",
            name="standard_shape"),
        CheckConstraint("status <> 'delivered' OR delivered_at IS NOT NULL",
                        name="delivered_has_timestamp"),
        # One replacement per ticket: retries cannot ship two replacements.
        Index("uq_orders_replacement_per_ticket", "source_ticket_id", unique=True,
              postgresql_where=text("order_type = 'replacement'")),
        Index("ix_orders_status", "status"),
    )


class OrderLine(IdPk, Base):
    __tablename__ = "order_lines"

    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal]      # 0 for replacement lines
    line_total: Mapped[Decimal]

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_nonnegative"),
        CheckConstraint("line_total = quantity * unit_price", name="line_total_arithmetic"),
        UniqueConstraint("order_id", "product_id"),
    )


class Enquiry(IdPk, Timestamps, Versioned, Base):
    """What a visitor typed into the public website form (migration 0011).

    The only table that holds the visitor's details until a company and contact are created from
    them: tool executions, events, the audit trail and emails carry the reference, never the text.
    """

    __tablename__ = "enquiries"

    # Random (not a counter), so it reveals nothing about volume and cannot be guessed.
    reference: Mapped[str] = mapped_column(String(13), unique=True)
    contact_name: Mapped[str] = mapped_column(String(160))         # PII
    company_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(254))         # PII; NULL once cleared
    phone: Mapped[str | None] = mapped_column(String(32))          # PII
    message: Mapped[str] = mapped_column(String(2000))             # PII, untrusted free text
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    status: Mapped[EnquiryStatus] = enum_column(EnquiryStatus, "status",
                                                default=EnquiryStatus.RECEIVED)
    review_reason: Mapped[EnquiryReview | None] = enum_column(EnquiryReview, "review_reason")
    # Public demo: records made from this enquiry carry the reference instead of the typed names,
    # because other visitors can read them (docs/architecture/05-security-approvals.md §8).
    hide_identity: Mapped[bool] = mapped_column(server_default=false())
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), index=True)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), index=True)
    quote_id: Mapped[int | None] = mapped_column(ForeignKey("quotes.id"), index=True)
    received_at: Mapped[dt.datetime]
    cleared_at: Mapped[dt.datetime | None]     # personal details removed (retention or erasure)

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("status <> 'needs_review' OR review_reason IS NOT NULL",
                        name="review_has_reason"),
        Index("ix_enquiries_status", "status"),
        Index("ix_enquiries_email", "email"),
    )
