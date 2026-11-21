"""Phase 7 guard sweep: every service protects its own invariants, without the policy layer.

Configs A and C run every write through the full executor, whose policy check refuses an
over-balance refund or credit with a readable reason. Config B's *reduced* executor has no policy
engine (by design: it is "C minus the control layer"). Business **policies** (return window,
approval limits, discount caps, credit hold) are meant to be missing there; that is what the
benchmark measures. Data **invariants** are not: a service must never crash on them, and money must
never move when the books could not record it.

FIN-036 in Config B's held-out run found the first such gap (a credit above the outstanding
amount crashed ``derive_invoice_status``). This sweep checked the rest and found a worse one: a
refund above what the customer paid was requested, processed and **paid out by the gateway**
before the invoice CHECK refused the bookkeeping. Each case below goes through the reduced
executor and must end in a typed refusal (never ``INTERNAL_ERROR``) with no new business rows and
no payout.
"""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import factories as f
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock
from app.database.session import get_engine
from app.gateway.simulated import SimulatedGateway
from app.models import Customer, Invoice, RefundRequest, SimGatewayPayout, User
from app.models.enums import RefundStatus, RunChannel, SystemConfig, ToolExecutionStatus
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor, ToolOutcome
from app.workflows.runs import RunRecorder

D = Decimal
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)
BUSINESS_TABLES = ("support_tickets", "refund_requests", "credit_notes", "orders", "invoices",
                   "payment_allocations", "approval_requests", "quotes")
TYPED_REFUSALS = {"VALIDATION_ERROR", "INVALID_STATE_TRANSITION", "NOT_FOUND",
                  "CONSTRAINT_VIOLATION"}


def reduced_call(s: Session, tool: str, who: str, **args: Any) -> ToolOutcome:
    clock = FrozenClock(NOW)
    actor = s.scalar(select(User).where(User.email == f"{who}@flowops.local"))
    assert actor is not None
    rec = RunRecorder.create(s, actor=actor, text="guard sweep", config=SystemConfig.BASIC_LLM,
                             channel=RunChannel.API, clock=clock)
    executor = ToolExecutor(default_registry(), clock=clock, reduced=True,
                            gateway=SimulatedGateway(get_engine("app", test=True)))
    return executor.execute(s, tool=tool, args=args, actor=actor, run_id=rec.run.id,
                            policies=load_active_policies(s))


def counts(s: Session) -> dict[str, int]:
    return {t: int(s.scalar(text(f"SELECT count(*) FROM {t}")) or 0) for t in BUSINESS_TABLES}


def all_payouts() -> int:
    with Session(get_engine("app", test=True)) as s:
        return int(s.scalar(select(func.count()).select_from(SimGatewayPayout)) or 0)


def customer_id(s: Session, number: str) -> int:
    found = s.scalar(select(Customer.id).where(Customer.customer_number == number))
    assert found is not None
    return found


@dataclass(frozen=True)
class Case:
    name: str
    tool: str
    who: str
    args: dict[str, Any]
    setup: Callable[[Session], None] | None = None
    reason: str = ""                # a fragment of the expected detail


def _payment_for_cust_1002(s: Session) -> None:
    f.make_payment(s, customer_id=customer_id(s, "CUST-1002"), amount=D("500000.00"), memo=None,
                   payment_reference="GUARD-PAY-1")
    s.commit()


CASES = [
    Case("refund above what was paid", "request_refund", "support.agent1",
         {"invoice_number": "INV-1001", "amount": "141600.01", "reason_code": "damaged_item"},
         reason="exceeds the refundable balance"),
    Case("refund on an invoice never paid", "request_refund", "support.agent1",
         {"invoice_number": "INV-1002", "amount": "100.00", "reason_code": "damaged_item"},
         reason="exceeds the refundable balance 0.00"),
    Case("credit above the outstanding amount", "issue_credit_note", "support.agent1",
         {"invoice_number": "INV-1002", "amount": "999999.00", "reason_code": "goodwill"},
         reason="exceeds the outstanding"),
    Case("credit on a settled invoice", "issue_credit_note", "support.agent1",
         {"invoice_number": "INV-1001", "amount": "10.00", "reason_code": "goodwill"},
         reason="exceeds the outstanding 0.00"),
    Case("allocation above what the invoice owes", "allocate_payment", "finance.analyst1",
         {"payment_reference": "GUARD-PAY-1", "invoice_number": "INV-1004",
          "amount": "400000.00"}, setup=_payment_for_cust_1002, reason="outstanding"),
    Case("allocation to another customer's invoice", "allocate_payment", "finance.analyst1",
         {"payment_reference": "GUARD-PAY-1", "invoice_number": "INV-1002", "amount": "10.00"},
         setup=_payment_for_cust_1002, reason="different customers"),
    Case("settling a refund that is not being processed", "settle_refund", "support.agent1",
         {"refund_number": "RF-9999"}, reason="not found"),
]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_an_out_of_bounds_call_without_the_policy_layer_is_refused_cleanly(
        db: Session, case: Case) -> None:
    if case.setup:
        case.setup(db)
    before, paid_before = counts(db), all_payouts()
    out = reduced_call(db, case.tool, case.who, **case.args)
    assert out.status == ToolExecutionStatus.FAILED, (out.status, out.detail)
    assert out.error_code in TYPED_REFUSALS, (out.error_code, out.detail)
    assert case.reason in (out.detail or ""), out.detail
    assert counts(db) == before and all_payouts() == paid_before


def test_money_never_leaves_for_a_refund_the_books_cannot_record(db: Session) -> None:
    """Last line before the gateway: a refund already in ``processing`` whose amount exceeds what
    is left of the payment (reachable only through bad data now that requests are checked) is
    failed with a reason, and the gateway is never called."""
    inv_1002 = db.scalar(select(Invoice.id).where(Invoice.invoice_number == "INV-1002"))
    refund = f.make_refund(db, invoice_id=inv_1002, amount=D("100.00"),
                           status=RefundStatus.PROCESSING)
    db.commit()
    db.refresh(refund)
    paid_before = all_payouts()
    out = reduced_call(db, "settle_refund", "support.agent1", refund_number=refund.refund_number)
    assert out.succeeded and out.result is not None and out.result["status"] == "failed"
    assert "exceeds the 0.00 left of the payment" in out.result["failure_reason"]
    assert all_payouts() == paid_before
    stored = db.get_one(RefundRequest, refund.id, populate_existing=True)
    assert stored.status == RefundStatus.FAILED
