"""Opening balances (Phase 13, P1 remainder): invoices still open in the accounting software
(Tally, Zoho) when a business starts using FlowOps, imported from a CSV export.

Each row becomes an invoice of kind ``opening_balance`` with no FlowOps order, for the amount
**still to collect** (total minus what the accounting software already received). It starts
unpaid; payments are then recorded and matched in FlowOps like any other invoice (the matcher also
recognises the external number in a memo). Refunds and credit notes stay in the accounting
software (they refuse an opening balance). Imports are all or nothing.
"""

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationFailedError
from app.core.money import money
from app.models import Company, Customer, Invoice
from app.models.enums import InvoiceKind, InvoiceStatus

MAX_IMPORT_ROWS = 2000
_EXTERNAL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/._\- ]{0,39}$")
_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y")


@dataclass
class RowVerdict:
    row: int                       # 1-based data row (the header is row 0)
    key: str                       # the external invoice number, for the preview
    errors: list[str] = field(default_factory=list)
    plan: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def parse_date(value: Any) -> dt.date | None:
    text = str(value or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).replace(tzinfo=dt.UTC).date()   # a calendar day
        except ValueError:
            continue
    return None


def _amount(value: Any, *, default: Decimal | None = None) -> Decimal | None:
    text = str(value or "").replace(",", "").replace("₹", "").strip()
    if not text:
        return default
    try:
        return money(Decimal(text))
    except (InvalidOperation, ValueError):
        return None


def _customers(session: Session, keys: list[str]) -> dict[str, tuple[Customer, Company]]:
    """Customers by lower-cased company name and by domain."""
    wanted = {k.strip().lower() for k in keys if k and k.strip()}
    rows = session.execute(select(Customer, Company)
                           .join(Company, Customer.company_id == Company.id)
                           .where(func.lower(Company.name).in_(wanted)
                                  | func.lower(Company.domain).in_(wanted))).all()
    found: dict[str, tuple[Customer, Company]] = {}
    for customer, company in rows:
        found[company.name.lower()] = (customer, company)
        if company.domain:
            found[company.domain.lower()] = (customer, company)
    return found


def plan_import(session: Session, rows: list[dict[str, Any]]) -> list[RowVerdict]:
    """Check every row without writing."""
    numbers = [str(r.get("external_number") or "").strip() for r in rows]
    existing = set(session.scalars(select(Invoice.external_number).where(
        func.lower(Invoice.external_number).in_([n.lower() for n in numbers if n]))))
    existing_lower = {e.lower() for e in existing if e}
    customers = _customers(session, [str(r.get("customer") or "") for r in rows])
    seen: dict[str, int] = {}
    verdicts: list[RowVerdict] = []
    for i, (raw, number) in enumerate(zip(rows, numbers, strict=True), start=1):
        v = RowVerdict(row=i, key=number or "(no invoice number)")
        if not _EXTERNAL.match(number):
            v.errors.append("external_number (the invoice number in your accounting software) "
                            "must be 1-40 characters: letters, digits, / . _ - or spaces")
        elif number.lower() in seen:
            v.errors.append(f"invoice number repeats row {seen[number.lower()]}")
        elif number.lower() in existing_lower:
            v.errors.append("this invoice number was already imported")
        seen.setdefault(number.lower(), i)
        who = str(raw.get("customer") or "").strip()
        match = customers.get(who.lower())
        if not who:
            v.errors.append("customer is required (the company name or its domain)")
        elif match is None:
            v.errors.append(f"no customer named {who!r}: import or create the customer first")
        issue = parse_date(raw.get("issue_date"))
        if issue is None:
            v.errors.append("issue_date must be a date like 2026-10-31 or 31-10-2026")
        due_raw = str(raw.get("due_date") or "").strip()
        due = parse_date(due_raw) if due_raw else None
        if due_raw and due is None:
            v.errors.append("due_date must be a date like 2026-11-30 or 30-11-2026")
        if due is None and issue is not None and match is not None:
            due = issue + dt.timedelta(days=match[0].payment_terms_days)
        if issue is not None and due is not None and due < issue:
            v.errors.append("due_date is before issue_date")
        total, paid = _amount(raw.get("total")), _amount(raw.get("amount_paid"),
                                                         default=Decimal("0.00"))
        if total is None or total <= 0:
            v.errors.append("total must be a positive amount")
        if paid is None or paid < 0:
            v.errors.append("amount_paid must be an amount (0 if nothing was received)")
        elif total is not None and total > 0 and paid >= total:
            v.errors.append("nothing is left to collect (amount_paid is the whole total): leave "
                            "this invoice out")
        if v.ok and match is not None and issue is not None and due is not None \
                and total is not None and paid is not None:
            v.plan = {"external_number": number, "customer_id": match[0].id,
                      "company": match[1].name, "issue_date": issue, "due_date": due,
                      "to_collect": money(total - paid)}
        verdicts.append(v)
    return verdicts


def import_rows(session: Session, rows: list[dict[str, Any]]) -> list[Invoice]:
    """Create every invoice or none (raises with each row's problems)."""
    if not rows:
        raise ValidationFailedError("the file has no rows")
    if len(rows) > MAX_IMPORT_ROWS:
        raise ValidationFailedError(f"at most {MAX_IMPORT_ROWS} rows per import")
    verdicts = plan_import(session, rows)
    problems = [{"row": v.row, "key": v.key, "errors": v.errors} for v in verdicts if v.errors]
    if problems:
        raise ValidationFailedError(f"{len(problems)} of {len(rows)} rows have problems; nothing "
                                    "was imported", extra={"errors": problems})
    created = []
    for v in verdicts:
        p = v.plan
        invoice = Invoice(kind=InvoiceKind.OPENING_BALANCE, order_id=None,
                          customer_id=p["customer_id"], external_number=p["external_number"],
                          status=InvoiceStatus.ISSUED, issue_date=p["issue_date"],
                          due_date=p["due_date"], subtotal=p["to_collect"],
                          tax_amount=Decimal("0.00"), total_amount=p["to_collect"])
        session.add(invoice)
        created.append(invoice)
    session.flush()
    return created
