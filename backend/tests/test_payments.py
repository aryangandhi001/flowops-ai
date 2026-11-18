"""Payments: record → (event) deterministic match → allocate or flag + escalate.

Seed facts used: INV-1004 (CUST-1002) total 1,06,200 with 50,000 paid (KOTAK-NEFT-41902 on
2026-10-18); INV-1006 (CUST-1005) unpaid 88,500 with SBI-NEFT-77410 waiting, memo naming it;
INV-1002 (CUST-1001) unpaid 89,680.
"""

import datetime as dt
from decimal import Decimal
from typing import Any

import factories as f
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock
from app.models import Escalation, Invoice, Payment, User
from app.models.enums import (
    EscalationReason,
    InvoiceStatus,
    PaymentStatus,
    ToolExecutionStatus,
)
from app.outbox.dispatcher import OutboxDispatcher
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor

D = Decimal
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


class Finance:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.clock = FrozenClock(NOW)
        self.executor = ToolExecutor(default_registry(), clock=self.clock)
        self.dispatcher = OutboxDispatcher(self.executor, clock=self.clock)
        analyst = db.scalar(select(User).where(User.email == "finance.analyst1@flowops.local"))
        assert analyst is not None
        self.analyst = analyst

    def call(self, tool: str, **args: Any) -> Any:
        run = f.make_run(self.db, actor_user_id=self.analyst.id)
        self.db.commit()
        return self.executor.execute(self.db, tool=tool, args=args, actor=self.analyst,
                                     run_id=run.id, policies=load_active_policies(self.db))

    def record(self, reference: str, amount: str, customer: str | None, memo: str | None = None,
               received_at: dt.datetime = NOW) -> Any:
        args: dict[str, Any] = {"payment_reference": reference, "amount": amount,
                                "received_at": received_at.isoformat(), "payer_name": "Payer",
                                "method": "bank_transfer", "memo": memo}
        if customer:
            args["customer_number"] = customer
        out = self.call("record_payment", **args)
        assert out.succeeded, out
        self.dispatcher.dispatch_once(self.db)
        return self.payment(reference)

    def payment(self, reference: str) -> Payment:
        found = self.db.scalar(select(Payment).where(Payment.payment_reference == reference)
                               .execution_options(populate_existing=True))
        assert found is not None
        return found

    def invoice(self, number: str) -> Invoice:
        found = self.db.scalar(select(Invoice).where(Invoice.invoice_number == number)
                               .execution_options(populate_existing=True))
        assert found is not None
        return found

    def escalation_for(self, reference: str) -> Escalation | None:
        return self.db.scalar(select(Escalation).where(Escalation.entity_type == "payment",
                                                       Escalation.entity_id == reference))


@pytest.fixture
def fin(db: Session) -> Finance:
    return Finance(db)


def test_amount_matching_one_open_invoice_is_allocated(fin: Finance) -> None:
    payment = fin.record("HDFC-NEFT-90001", "56200.00", "CUST-1002", memo="balance payment")
    assert payment.status == PaymentStatus.ALLOCATED
    invoice = fin.invoice("INV-1004")
    assert invoice.amount_paid == D("106200.00") and invoice.status == InvoiceStatus.PAID


def test_memo_naming_an_invoice_is_allocated(fin: Finance) -> None:
    payment = fin.record("YES-UPI-90002", "1000.00", "CUST-1001", memo="part pymt inv1002")
    assert payment.status == PaymentStatus.ALLOCATED
    assert fin.invoice("INV-1002").status == InvoiceStatus.PARTIALLY_PAID


def test_suspected_duplicate_is_flagged_and_escalated(fin: Finance) -> None:
    payment = fin.record("KOTAK-NEFT-90003", "50000.00", "CUST-1002", memo="INV-1004")
    assert payment.status == PaymentStatus.FLAGGED_DUPLICATE
    assert fin.invoice("INV-1004").amount_paid == D("50000.00")          # untouched
    escalation = fin.escalation_for("KOTAK-NEFT-90003")
    assert escalation is not None
    assert escalation.reason_code == EscalationReason.SUSPECTED_DUPLICATE_PAYMENT


@pytest.mark.parametrize(("reference", "customer", "memo"), [
    ("AXIS-NEFT-90004", "CUST-1001", None),                  # amount matches nothing
    ("AXIS-NEFT-90005", None, "INV-1002"),                   # unknown payer
    ("AXIS-NEFT-90006", "CUST-1002", "for INV-1002"),       # memo names another customer's invoice
])
def test_ambiguous_payments_go_to_a_human(fin: Finance, reference: str, customer: str | None,
                                          memo: str | None) -> None:
    payment = fin.record(reference, "1234.00", customer, memo=memo)
    assert payment.status == PaymentStatus.NEEDS_REVIEW
    escalation = fin.escalation_for(reference)
    assert escalation is not None and escalation.reason_code == EscalationReason.AMBIGUOUS_MATCH


def test_waiting_seed_payment_matches_by_memo(fin: Finance, db: Session) -> None:
    f.make_event(db, event_type="payment.recorded", aggregate_type="payment", aggregate_id=1,
                 payload={"payment_reference": "SBI-NEFT-77410"})
    db.commit()
    fin.dispatcher.dispatch_once(db)
    assert fin.payment("SBI-NEFT-77410").status == PaymentStatus.ALLOCATED
    assert fin.invoice("INV-1006").status == InvoiceStatus.PAID


def test_duplicate_bank_reference_is_refused(fin: Finance) -> None:
    out = fin.call("record_payment", payment_reference="HDFC-TXN-88120", amount="10.00",
                   received_at=NOW.isoformat(), payer_name="x", method="upi")
    assert out.status == ToolExecutionStatus.FAILED
    assert out.extra["constraint"] == "uq_payments_payment_reference"


def test_a_payment_time_without_a_timezone_is_a_validation_error(fin: Finance) -> None:
    """Found by the first Config B benchmark run: a naive time passed validation and then
    crashed the executor's canonical hashing, leaving the run stuck in 'running'."""
    out = fin.call("record_payment", payment_reference="TEST-NAIVE-001", amount="10.00",
                   received_at="2026-10-20T10:00:00", payer_name="x", method="upi")
    assert out.status == ToolExecutionStatus.VALIDATION_FAILED
    assert out.extra["errors"][0]["loc"] == ["received_at"]


def test_over_allocation_is_refused(fin: Finance) -> None:
    out = fin.call("allocate_payment", payment_reference="SBI-NEFT-77410",
                   invoice_number="INV-1006", amount="88500.01")
    assert out.status == ToolExecutionStatus.FAILED and out.error_code == "VALIDATION_ERROR"
    assert fin.invoice("INV-1006").amount_paid == D("0.00")


def test_partial_allocation_then_no_second_row_for_the_same_pair(fin: Finance) -> None:
    out = fin.call("allocate_payment", payment_reference="SBI-NEFT-77410",
                   invoice_number="INV-1006", amount="50000.00")
    assert out.succeeded, out
    again = fin.call("allocate_payment", payment_reference="SBI-NEFT-77410",
                     invoice_number="INV-1006", amount="1000.00")
    assert again.status == ToolExecutionStatus.FAILED and again.error_code == "VALIDATION_ERROR"
    payment = fin.payment("SBI-NEFT-77410")
    assert payment.allocated_amount == D("50000.00")
    assert payment.status == PaymentStatus.PARTIALLY_ALLOCATED
    assert fin.invoice("INV-1006").status == InvoiceStatus.PARTIALLY_PAID
