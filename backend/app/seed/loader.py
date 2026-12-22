"""Idempotent seed loader for policies and the synthetic base world.

Idempotency rule: every record is looked up by its **natural key** (email, sku, domain,
``*_number``, ``payment_reference``); if it exists it is left untouched, otherwise it is inserted.
Running the loader twice therefore changes nothing. Existing rows are never modified: a fixture
edit does not silently rewrite a database that has since diverged.

The loader runs as the database **owner**, not the application role: it advances sequences
(``setval``), which the application role is not permitted to do.
"""

import datetime as dt
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import REPO_ROOT
from app.core.money import ZERO, money
from app.core.security import Role
from app.core.text import normalize_company_name
from app.models import (
    BusinessPolicy,
    Company,
    Contact,
    Customer,
    Invoice,
    Lead,
    Opportunity,
    Order,
    OrderLine,
    Payment,
    PaymentAllocation,
    Product,
    Quote,
    QuoteLine,
    SupportTicket,
    User,
)
from app.models.enums import (
    InvoiceStatus,
    LeadStatus,
    OpportunityStage,
    OrderStatus,
    OrderType,
    PaymentMethod,
    PaymentStatus,
    QuoteStatus,
    ReconciliationStatus,
    ResolutionType,
    TicketCategory,
    TicketChannel,
    TicketPriority,
    TicketStatus,
)
from app.policies.catalog import POLICY_CATALOG, validate_policy_set

DEFAULT_POLICIES_PATH = REPO_ROOT / "config" / "policies.yaml"
DEFAULT_WORLD_PATH = REPO_ROOT / "benchmark" / "datasets" / "fixtures" / "base_world_v1.yaml"
SYSTEM_USER_EMAIL = "system@flowops.local"

# sequence → (table, column) whose numeric suffix the sequence must stay ahead of
NUMBER_SEQUENCES = {
    "quote_number_seq": ("quotes", "quote_number"),
    "customer_number_seq": ("customers", "customer_number"),
    "order_number_seq": ("orders", "order_number"),
    "ticket_number_seq": ("support_tickets", "ticket_number"),
    "invoice_number_seq": ("invoices", "invoice_number"),
    "credit_note_number_seq": ("credit_notes", "credit_note_number"),
    "refund_number_seq": ("refund_requests", "refund_number"),
}


class SeedError(ValueError):
    """The fixture refers to something that does not exist or is malformed."""


class _Loader:
    def __init__(self, session: Session, *, shift: dt.timedelta = dt.timedelta(0)) -> None:
        self.s = session
        self.shift = shift
        self.created: Counter[str] = Counter()

    def _timestamp(self, value: str) -> dt.datetime:
        parsed = dt.datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise SeedError(f"timestamp without timezone in fixture: {value}")
        return parsed + self.shift

    def _date(self, value: str) -> dt.date:
        return dt.date.fromisoformat(value) + self.shift

    # --- lookup helpers ---------------------------------------------------------------------

    def _find(self, model: type[Any], **key: Any) -> Any | None:
        return self.s.scalars(select(model).filter_by(**key)).one_or_none()

    def _require(self, model: type[Any], what: str, **key: Any) -> Any:
        found = self._find(model, **key)
        if found is None:
            raise SeedError(f"fixture references unknown {what}: {key}")
        return found

    def _ensure(self, model: type[Any], key: dict[str, Any],
                values: dict[str, Any]) -> tuple[Any, bool]:
        """Return (row, created). Existing rows are returned unchanged."""
        existing = self._find(model, **key)
        if existing is not None:
            return existing, False
        row = model(**key, **values)
        self.s.add(row)
        self.s.flush()   # assigns the id and lets the database check constraints immediately
        self.created[model.__tablename__] += 1
        return row, True

    def _user_id(self, email: str) -> int:
        return int(self._require(User, "user", email=email).id)

    def _company(self, domain: str) -> Company:
        return self._require(Company, "company", domain=domain)  # type: ignore[no-any-return]

    def _product(self, sku: str) -> Product:
        return self._require(Product, "product", sku=sku)  # type: ignore[no-any-return]

    # --- entities ---------------------------------------------------------------------------

    def users(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            self._ensure(User, {"email": r["email"]}, {
                "display_name": r["display_name"], "role": Role(r["role"]),
                "is_active": r.get("is_active", True)})

    def products(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            self._ensure(Product, {"sku": r["sku"]}, {
                "name": r["name"], "unit_price": money(r["unit_price"]),
                "is_physical": r["is_physical"]})

    def companies(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            self._ensure(Company, {"domain": r["domain"]}, {
                "name": r["name"], "normalized_name": normalize_company_name(r["name"]),
                "industry": r.get("industry")})

    def contacts(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            self._ensure(Contact, {"email": r["email"]}, {
                "company_id": self._company(r["company"]).id, "full_name": r["full_name"],
                "phone": r.get("phone"), "title": r.get("title")})

    def customers(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            contact = self._require(Contact, "contact", email=r["billing_contact"])
            self._ensure(Customer, {"customer_number": r["customer_number"]}, {
                "company_id": self._company(r["company"]).id, "billing_contact_id": contact.id,
                "payment_terms_days": r["payment_terms_days"], "credit_hold": r["credit_hold"]})

    def _lead(self, company_domain: str, sku: str) -> Lead:
        return self._require(Lead, "lead", company_id=self._company(company_domain).id,  # type: ignore[no-any-return]
                             product_id=self._product(sku).id)

    def leads(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            contact = self._require(Contact, "contact", email=r["contact"])
            key = {"company_id": self._company(r["company"]).id,
                   "product_id": self._product(r["product"]).id, "source": r["source"]}
            self._ensure(Lead, key, {
                "contact_id": contact.id, "quantity": r.get("quantity"),
                "budget_amount": money(r["budget_amount"]) if "budget_amount" in r else None,
                "status": LeadStatus(r["status"]),
                "qualification_score": r.get("qualification_score"),
                "created_by": self._user_id(r["created_by"])})

    def opportunities(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            lead = self._lead(r["lead"]["company"], r["lead"]["product"])
            self._ensure(Opportunity, {"lead_id": lead.id}, {
                "company_id": lead.company_id, "owner_id": self._user_id(r["owner"]),
                "stage": OpportunityStage(r["stage"]),
                "expected_value": money(r["expected_value"])})

    def quotes(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            lead = self._lead(r["opportunity"]["company"], r["opportunity"]["product"])
            opportunity = self._require(Opportunity, "opportunity", lead_id=lead.id)
            quote, created = self._ensure(Quote, {"quote_number": r["quote_number"]}, {
                "opportunity_id": opportunity.id, "revision": r["revision"],
                "status": QuoteStatus(r["status"]), "subtotal": money(r["subtotal"]),
                "discount_pct": money(r["discount_pct"]),
                "discount_amount": money(r["discount_amount"]), "tax_rate": r["tax_rate"],
                "tax_amount": money(r["tax_amount"]), "total": money(r["total"]),
                "valid_until": self._date(r["valid_until"]),
                "created_by": self._user_id(r["created_by"])})
            if created:
                for line in r["lines"]:
                    self.s.add(QuoteLine(
                        quote_id=quote.id, product_id=self._product(line["product"]).id,
                        quantity=line["quantity"], unit_price=money(line["unit_price"]),
                        line_total=money(line["line_total"])))
                self.s.flush()

    def orders(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            customer = self._require(Customer, "customer", customer_number=r["customer"])
            order, created = self._ensure(Order, {"order_number": r["order_number"]}, {
                "customer_id": customer.id, "order_type": OrderType.STANDARD,
                "status": OrderStatus(r["status"]), "subtotal": money(r["subtotal"]),
                "tax_amount": money(r["tax_amount"]), "total_amount": money(r["total_amount"]),
                "ordered_at": self._timestamp(r["ordered_at"]),
                "delivered_at": self._timestamp(r["delivered_at"]) if "delivered_at" in r else None,
                "created_by": self._user_id(r["created_by"])})
            if created:
                for line in r["lines"]:
                    self.s.add(OrderLine(
                        order_id=order.id, product_id=self._product(line["product"]).id,
                        quantity=line["quantity"], unit_price=money(line["unit_price"]),
                        line_total=money(line["line_total"])))
                self.s.flush()

    def invoices(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            order = self._require(Order, "order", order_number=r["order"])
            self._ensure(Invoice, {"invoice_number": r["invoice_number"]}, {
                "order_id": order.id, "customer_id": order.customer_id,
                "status": InvoiceStatus(r["status"]),
                "issue_date": self._date(r["issue_date"]),
                "due_date": self._date(r["due_date"]),
                # An invoice bills exactly what the order states.
                "subtotal": order.subtotal, "tax_amount": order.tax_amount,
                "total_amount": order.total_amount,
                "amount_paid": money(r["amount_paid"]),
                "reconciliation_status": ReconciliationStatus(r["reconciliation_status"]),
                "reconciled_at": (self._timestamp(r["reconciled_at"])
                                  if "reconciled_at" in r else None)})

    def payments(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            customer = self._require(Customer, "customer", customer_number=r["customer"])
            allocated = sum((money(a["amount"]) for a in r["allocations"]), ZERO)
            key = {"payment_reference": r["payment_reference"]}
            payment, created = self._ensure(Payment, key, {
                "customer_id": customer.id, "amount": money(r["amount"]),
                "received_at": self._timestamp(r["received_at"]), "payer_name": r["payer_name"],
                "memo": r.get("memo"), "method": PaymentMethod(r["method"]),
                "status": PaymentStatus(r["status"]), "allocated_amount": allocated})
            if created:
                for a in r["allocations"]:
                    invoice = self._require(Invoice, "invoice", invoice_number=a["invoice"])
                    self.s.add(PaymentAllocation(payment_id=payment.id, invoice_id=invoice.id,
                                                 amount=money(a["amount"])))
                self.s.flush()

    def tickets(self, rows: list[dict[str, Any]]) -> None:
        for r in rows:
            customer = self._require(Customer, "customer", customer_number=r["customer"])
            contact = self._require(Contact, "contact", email=r["contact"])
            order = self._require(Order, "order", order_number=r["order"])
            resolution = r.get("resolution_type")
            self._ensure(SupportTicket, {"ticket_number": r["ticket_number"]}, {
                "customer_id": customer.id, "contact_id": contact.id, "order_id": order.id,
                "channel": TicketChannel(r["channel"]), "subject": r["subject"],
                "description": r["description"], "category": TicketCategory(r["category"]),
                "priority": TicketPriority(r["priority"]), "status": TicketStatus(r["status"]),
                "resolution_type": ResolutionType(resolution) if resolution else None,
                "resolution_summary": r.get("resolution_summary"),
                "resolved_at": self._timestamp(r["resolved_at"]) if "resolved_at" in r else None,
                "created_by": self._user_id(r["created_by"])})

    def policies(self, policies: dict[str, dict[str, Any]]) -> None:
        validate_policy_set(policies)
        system_id = self._user_id(SYSTEM_USER_EMAIL)
        for key, parameters in policies.items():
            if self._find(BusinessPolicy, policy_key=key, is_active=True) is not None:
                continue   # an active version exists (possibly newer than the file); keep it
            spec = POLICY_CATALOG[key]
            self.s.add(BusinessPolicy(
                policy_key=key, version=1, domain=spec.domain, description=spec.description,
                parameters=parameters, is_active=True, created_by=system_id))
            self.s.flush()
            self.created["business_policies"] += 1


def advance_sequences(session: Session) -> None:
    """Move each business-number sequence past the highest seeded number.

    Seed rows carry explicit numbers (``INV-1008``); without this, the next generated number would
    collide with them. ``setval(seq, n)`` makes the next ``nextval`` return ``n + 1``.

    **Never backwards.** A number taken by a transaction that later rolled back is not in the
    table, but it may exist outside it: a refund number is the payout's idempotency key at the
    gateway, and a payout can commit there while our transaction rolls back (lost response).
    Resetting the sequence to the table's maximum would hand that number out again, and the
    gateway would replay the old payout for a different refund. So the new value is the largest
    of 1000, the table's maximum and the last number the sequence has issued. (A fresh sequence
    has issued nothing: ``is_called`` is false and ``last_value`` is its start, so it counts as
    ``last_value - 1``. Fresh databases, such as each benchmark sandbox, therefore number exactly
    as before: the first generated number follows the seeded ones.)
    """
    for sequence, (table, column) in NUMBER_SEQUENCES.items():
        session.execute(text(
            f"SELECT setval('{sequence}', GREATEST(1000, COALESCE("
            f"(SELECT max(split_part({column}, '-', 2)::bigint) FROM {table}), 1000), "
            f"(SELECT CASE WHEN is_called THEN last_value ELSE last_value - 1 END "
            f"FROM {sequence})))"))


def seed_database(session: Session, *, policies_path: Path = DEFAULT_POLICIES_PATH,
                  world_path: Path = DEFAULT_WORLD_PATH,
                  today: dt.date | None = None) -> dict[str, int]:
    """Load the base world and policies. Returns rows created per table (empty on a re-run).

    The world is written as of its ``reference_date``. ``today`` moves every date by the days
    between the two (a public demo runs on the real clock); without it the dates stay as written,
    which development, the tests and the benchmark rely on."""
    world = yaml.safe_load(world_path.read_text(encoding="utf-8"))
    policies = yaml.safe_load(policies_path.read_text(encoding="utf-8"))
    shift = (dt.timedelta(0) if today is None
             else today - dt.date.fromisoformat(world["reference_date"]))
    loader = _Loader(session, shift=shift)
    # Order follows foreign-key dependencies.
    for section in ("users", "products", "companies", "contacts", "customers", "leads",
                    "opportunities", "quotes", "orders", "invoices", "payments", "tickets"):
        getattr(loader, section)(world.get(section, []))
    loader.policies(policies)
    advance_sequences(session)
    return dict(loader.created)


def seed_policies(session: Session, *,
                  policies_path: Path = DEFAULT_POLICIES_PATH) -> dict[str, int]:
    """Production seed: the ``system`` principal (event handlers act as it, and it owns the
    policy rows) and the business policies. No demo users, companies or records."""
    policies = yaml.safe_load(policies_path.read_text(encoding="utf-8"))
    loader = _Loader(session)
    loader.users([{"email": SYSTEM_USER_EMAIL, "display_name": "System", "role": "system"}])
    loader.policies(policies)
    return dict(loader.created)
