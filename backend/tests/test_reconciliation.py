"""Invoice reconciliation, the stuck-payout reconciler, and the worker tick."""

import datetime as dt
from decimal import Decimal
from typing import Any

import factories as f
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock
from app.database.session import get_engine
from app.gateway.simulated import SimulatedGateway
from app.models import Invoice, RefundRequest, SimGatewayPayout, User
from app.models.enums import RefundStatus, ToolExecutionStatus
from app.outbox.reconciler import reconcile_stuck_payouts
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor
from app.worker import tick

D = Decimal
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


@pytest.fixture
def gateway() -> SimulatedGateway:
    return SimulatedGateway(get_engine("app", test=True))


@pytest.fixture
def executor(gateway: SimulatedGateway) -> ToolExecutor:
    return ToolExecutor(default_registry(), clock=FrozenClock(NOW), gateway=gateway)


def _call(db: Session, executor: ToolExecutor, email: str, tool: str, **args: Any) -> Any:
    actor = db.scalar(select(User).where(User.email == email))
    assert actor is not None
    run = f.make_run(db, actor_user_id=actor.id)
    db.commit()
    return executor.execute(db, tool=tool, args=args, actor=actor, run_id=run.id,
                            policies=load_active_policies(db))


ANALYST = "finance.analyst1@flowops.local"


def test_consistent_invoice_is_reconciled_once(db: Session, executor: ToolExecutor) -> None:
    out = _call(db, executor, ANALYST, "reconcile_invoice", invoice_number="INV-1004")
    assert out.succeeded and out.result["reconciliation_status"] == "reconciled"
    again = _call(db, executor, ANALYST, "reconcile_invoice", invoice_number="INV-1004")
    assert again.error_code == "INVALID_STATE_TRANSITION"          # already reconciled


def test_numbers_that_disagree_need_review(db: Session, executor: ToolExecutor) -> None:
    invoice = f.make_invoice(db, amount_paid=D("100.00"), status="partially_paid")  # no allocation
    db.commit()
    out = _call(db, executor, ANALYST, "reconcile_invoice", invoice_number=invoice.invoice_number)
    assert out.succeeded and out.result["reconciliation_status"] == "needs_review"
    assert "allocations sum to 0" in out.result["problems"][0]


def test_reconciliation_needs_the_permission(db: Session, executor: ToolExecutor) -> None:
    out = _call(db, executor, "support.agent1@flowops.local", "reconcile_invoice",
                invoice_number="INV-1004")
    assert out.status == ToolExecutionStatus.UNAUTHORIZED


def test_stuck_payout_is_completed_without_paying_twice(db: Session, executor: ToolExecutor,
                                                        gateway: SimulatedGateway) -> None:
    agent = "support.agent1@flowops.local"
    number = _call(db, executor, agent, "request_refund", invoice_number="INV-1001",
                   amount="900.00", reason_code="damaged_item").result["refund_number"]
    assert _call(db, executor, agent, "process_refund", refund_number=number).succeeded
    gateway.lose_response_next = True                       # paid, but the response was lost
    lost = _call(db, executor, agent, "settle_refund", refund_number=number)
    assert lost.error_code == "DEPENDENCY_UNAVAILABLE"

    report = reconcile_stuck_payouts(db, executor, clock=FrozenClock(NOW),
                                     stale_after=dt.timedelta(0))
    assert report.settled == [number] and report.still_stuck == []
    refund = db.scalar(select(RefundRequest).where(RefundRequest.refund_number == number))
    assert refund is not None and refund.status == RefundStatus.PROCESSED
    assert db.scalar(select(func.count()).select_from(SimGatewayPayout)
                     .where(SimGatewayPayout.refund_number == number)) == 1
    invoice = db.scalar(select(Invoice).where(Invoice.invoice_number == "INV-1001"))
    assert invoice is not None and invoice.amount_refunded == D("900.00")


def test_fresh_processing_refunds_are_left_alone(db: Session, executor: ToolExecutor) -> None:
    agent = "support.agent1@flowops.local"
    number = _call(db, executor, agent, "request_refund", invoice_number="INV-1001",
                   amount="800.00", reason_code="damaged_item").result["refund_number"]
    _call(db, executor, agent, "process_refund", refund_number=number)
    report = reconcile_stuck_payouts(db, executor, clock=FrozenClock(NOW))   # default 5 minutes
    assert number not in report.settled


def test_worker_tick_with_nothing_to_do() -> None:
    assert tick(test=True).events == 0
