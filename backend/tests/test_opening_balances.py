"""Opening balances (Phase 13, P1 remainder): invoices still open in Tally/Zoho at go-live are
imported for the amount left to collect, all or nothing; payments match them (also by the
accounting software's number in a memo); refunds and credit notes stay in the accounting
software."""

import datetime as dt
from decimal import Decimal as D

import factories as f
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.errors import ValidationFailedError
from app.core.security import create_access_token
from app.models import Customer, Invoice, User
from app.models.enums import InvoiceKind, InvoiceStatus, PaymentMethod
from app.policies.engine import load_active_policies
from app.services.finance import credit_notes, opening_balances, payments, refunds


def _customer(db: Session, name: str = "Godavari Prints Pvt Ltd", terms: int = 30) -> str:
    company = f.make_company(db, name=name, normalized_name=name.lower(),
                             domain=f"{name.split()[0].lower()}.example")
    f.make_customer(db, company_id=company.id, payment_terms_days=terms)
    db.flush()
    return name


def _row(**o: str) -> dict[str, str | None]:
    return {"external_number": "TLY/2026/0412", "customer": "Godavari Prints Pvt Ltd",
            "issue_date": "31-10-2026", "due_date": None, "total": "1,18,000.00",
            "amount_paid": "18,000"} | o


def test_an_open_invoice_is_imported_for_what_is_left_to_collect(db: Session) -> None:
    _customer(db)
    [invoice] = opening_balances.import_rows(db, [_row()])
    assert invoice.kind == InvoiceKind.OPENING_BALANCE and invoice.order_id is None
    assert invoice.external_number == "TLY/2026/0412"
    assert invoice.total_amount == D("100000.00") and invoice.amount_paid == 0
    assert invoice.status == InvoiceStatus.ISSUED
    assert invoice.issue_date == dt.date(2026, 10, 31)
    assert invoice.due_date == dt.date(2026, 11, 30)           # the customer's 30-day terms
    assert invoice.invoice_number.startswith("INV-")


@pytest.mark.parametrize(("row", "problem"), [
    ({"customer": "Nobody Ltd"}, "no customer named"),
    ({"issue_date": "31/31/2026"}, "issue_date must be a date"),
    ({"amount_paid": "1,18,000.00"}, "nothing is left to collect"),
    ({"total": "-5"}, "total must be a positive amount"),
    ({"due_date": "2026-10-01"}, "due_date is before issue_date"),
    ({"external_number": ""}, "external_number"),
])
def test_every_problem_is_reported_and_nothing_is_written(db: Session, row: dict[str, str],
                                                          problem: str) -> None:
    _customer(db)
    before = db.query(Invoice).count()
    with pytest.raises(ValidationFailedError) as caught:
        opening_balances.import_rows(db, [_row(external_number="TLY/OK/1"), _row(**row)])
    errors = caught.value.extra["errors"]
    assert len(errors) == 1 and errors[0]["row"] == 2 and problem in " ".join(errors[0]["errors"])
    assert db.query(Invoice).count() == before                 # all or nothing


def test_duplicates_in_the_file_and_already_imported_are_refused(db: Session) -> None:
    _customer(db)
    opening_balances.import_rows(db, [_row()])
    verdicts = opening_balances.plan_import(db, [_row(), _row(external_number="TLY/2"),
                                                 _row(external_number="tly/2")])
    assert "already imported" in verdicts[0].errors[0]
    assert verdicts[1].ok and "repeats row 2" in verdicts[2].errors[0]


def test_a_payment_naming_the_external_number_settles_it(db: Session) -> None:
    name = _customer(db)
    [invoice] = opening_balances.import_rows(db, [_row()])
    cust = db.get_one(Customer, invoice.customer_id)
    payment = payments.record(db, reference="HDFC-IN-90001", customer=cust, amount=D("40000.00"),
                              received_at=dt.datetime.now(dt.UTC), payer_name=name,
                              memo="part payment against TLY/2026/0412", method=PaymentMethod.UPI)
    decision = payments.auto_match(db, payment, load_active_policies(db))
    assert decision.action == "allocate" and decision.invoice_number == invoice.invoice_number


def test_refunds_and_credit_notes_stay_in_the_accounting_software(db: Session) -> None:
    _customer(db)
    [invoice] = opening_balances.import_rows(db, [_row()])
    with pytest.raises(ValidationFailedError, match="opening balance"):
        refunds.create_request(db, invoice=invoice, ticket=None, amount=D("100.00"),
                               reason_code="damaged_item", requested_by=1)
    with pytest.raises(ValidationFailedError, match="opening balance"):
        credit_notes.issue(db, invoice=invoice, amount=D("100.00"), reason_code="goodwill",
                           reason_text=None, ticket_id=None, approval_request_id=None,
                           created_by=1)


def _bearer(db: Session, email: str) -> dict[str, str]:
    user = db.scalars(select(User).where(User.email == email)).one()
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=get_settings(), clock=SystemClock(),
                                token_version=user.token_version)
    return {"Authorization": f"Bearer {token}"}


def test_the_import_api_previews_then_imports_for_finance_managers(client: TestClient,
                                                                   db: Session) -> None:
    _customer(db)
    csv = ("Invoice No,Party Name,Invoice Date,Bill Amount,Received\n"
           "TLY/2026/0412,Godavari Prints Pvt Ltd,31-10-2026,\"1,18,000.00\",18000\n")
    rep = _bearer(db, "sales.rep1@flowops.local")
    assert client.post("/api/v1/finance/invoices/import/preview", headers=rep,
                       json={"csv": csv}).status_code == 403
    manager = _bearer(db, "finance.manager1@flowops.local")
    preview = client.post("/api/v1/finance/invoices/import/preview", headers=manager,
                          json={"csv": csv})
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] == 1 and preview.json()["summary"]["to_collect_rupees"] == 100000
    done = client.post("/api/v1/finance/invoices/import", headers=manager, json={"csv": csv})
    assert done.status_code in (200, 201), done.text
    assert done.json()["result"]["created"] == 1
    listed = client.get("/api/v1/finance/invoices?q=TLY/2026/0412", headers=manager).json()
    [row] = listed["items"]
    assert row["kind"] == "opening_balance" and row["order_number"] is None
    assert row["external_number"] == "TLY/2026/0412" and row["outstanding"] == "100000.00"
