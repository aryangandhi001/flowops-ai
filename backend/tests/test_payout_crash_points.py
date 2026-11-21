"""Phase 7: fault injection at every crash point of the refund payout (01 §8.3, §8.4).

The payout is the one step with an external side effect: the simulated gateway commits on its own
connection, so rolling back our transaction cannot undo a payout. The sequence is
Txn 1 (refund ``approved → processing``), the gateway call with key ``payout:{refund_number}``,
then Txn 2 (``processing → processed``, credit note, invoice amounts). A process can die between
any two of them. For each crash point there are two recoveries, and both must end with the
refund processed and **exactly one payout**:

* the run itself is recovered from its checkpoint (``ConfigC.recover``, a new process);
* the worker's stuck-payout reconciler finds the refund still ``processing``.

The lost-response case (gateway paid, caller saw a timeout) is in ``test_executor_refunds.py``
and ``test_reconciliation.py``.
"""

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from c_harness import EXPLAINED, Harness, to_approval
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock
from app.evaluation.invariants import check_all
from app.models import Invoice, RefundRequest, SimGatewayPayout, WorkflowRun
from app.models.enums import RefundStatus, RunStatus
from app.outbox.reconciler import reconcile_stuck_payouts
from app.services.finance import refunds
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor
from app.workflows.config_c.checkpoint import make_checkpointer

D = Decimal
AMOUNT = D("14160.00")


class SimulatedCrash(BaseException):
    """The process dying: not an Exception, so nothing in the application handles it."""


@pytest.fixture(scope="module")
def checkpointer() -> Iterator[Any]:
    saver, pool = make_checkpointer(test=True)
    yield saver
    pool.close()


@pytest.fixture
def h(db: Session, checkpointer: Any) -> Harness:
    return Harness(db, checkpointer)


def crash_before_tool(monkeypatch: pytest.MonkeyPatch, tool: str) -> None:
    """The process dies just before the first call of ``tool`` (after everything before it)."""
    original = ToolExecutor.execute
    fired = [False]

    def execute(self: ToolExecutor, session: Session, **kw: Any) -> Any:
        if kw["tool"] == tool and not fired[0]:
            fired[0] = True
            raise SimulatedCrash(f"died before {tool}")
        return original(self, session, **kw)

    monkeypatch.setattr(ToolExecutor, "execute", execute)


def crash_after_gateway_paid(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gateway has paid (its own committed transaction); the process dies before Txn 2."""
    original = refunds.settle
    fired = [False]

    def settle(session: Session, **kw: Any) -> Any:
        if not fired[0]:
            fired[0] = True
            raise SimulatedCrash("died after the gateway paid")
        return original(session, **kw)

    monkeypatch.setattr(refunds, "settle", settle)


def refund(h: Harness) -> RefundRequest:
    found = h.db.scalar(select(RefundRequest).order_by(RefundRequest.id.desc()).limit(1)
                        .execution_options(populate_existing=True))
    assert found is not None
    return found


def payouts(h: Harness, refund_number: str) -> int:
    with Session(h.gateway.engine) as s:
        return int(s.scalar(select(func.count()).select_from(SimGatewayPayout)
                            .where(SimGatewayPayout.refund_number == refund_number)) or 0)


def approved_run_crashing(h: Harness, monkeypatch: pytest.MonkeyPatch,
                          crash: str) -> WorkflowRun:
    """Submit the ₹14,160 refund, approve it, resume, and let the process die at ``crash``."""
    run = to_approval(h)
    h.decide(run)
    if crash == "after_gateway_paid":
        crash_after_gateway_paid(monkeypatch)
    else:
        crash_before_tool(monkeypatch, crash)
    with pytest.raises(SimulatedCrash):
        h.resume(run)
    h.db.rollback()
    left = h.db.get_one(WorkflowRun, run.id, populate_existing=True)
    assert left.status == RunStatus.RUNNING            # left behind by the dead process
    return left


def assert_paid_exactly_once(h: Harness) -> None:
    r = refund(h)
    assert r.status == RefundStatus.PROCESSED and r.gateway_reference is not None
    assert payouts(h, r.refund_number) == 1
    invoice = h.db.scalar(select(Invoice).where(Invoice.invoice_number == "INV-1001")
                          .execution_options(populate_existing=True))
    assert invoice is not None
    assert (invoice.amount_refunded, invoice.amount_credited) == (AMOUNT, AMOUNT)
    assert check_all(h.db) == []


# (crash point, refund status left behind, payouts already made)
CRASH_POINTS = [
    ("settle_refund", RefundStatus.PROCESSING, 0),        # after Txn 1, before the gateway call
    ("after_gateway_paid", RefundStatus.PROCESSING, 1),   # gateway paid, Txn 2 never committed
    ("resolve_ticket", RefundStatus.PROCESSED, 1),        # after Txn 2, before the ticket closes
]


@pytest.mark.parametrize(("crash", "left_status", "paid_before"), CRASH_POINTS,
                         ids=[c[0] for c in CRASH_POINTS])
def test_the_recovered_run_completes_with_one_payout(
        h: Harness, monkeypatch: pytest.MonkeyPatch, crash: str, left_status: RefundStatus,
        paid_before: int) -> None:
    run = approved_run_crashing(h, monkeypatch, crash)
    assert refund(h).status == left_status
    assert payouts(h, refund(h).refund_number) == paid_before
    h.llm.push(EXPLAINED)
    recovered = h.config().recover(h.db, run_id=run.id)   # a new process
    assert recovered.status == RunStatus.COMPLETED, recovered.outcome
    assert_paid_exactly_once(h)


@pytest.mark.parametrize(("crash", "left_status", "paid_before"), CRASH_POINTS[:2],
                         ids=[c[0] for c in CRASH_POINTS[:2]])
def test_the_reconciler_completes_a_payout_whose_run_died(
        h: Harness, monkeypatch: pytest.MonkeyPatch, crash: str, left_status: RefundStatus,
        paid_before: int) -> None:
    approved_run_crashing(h, monkeypatch, crash)
    monkeypatch.undo()                                       # the reconciler's process is healthy
    executor = ToolExecutor(default_registry(), clock=h.clock, gateway=h.gateway)
    report = reconcile_stuck_payouts(h.db, executor, clock=FrozenClock(h.clock.now()),
                                     stale_after=dt.timedelta(0))
    assert report.settled == [refund(h).refund_number] and report.still_stuck == []
    assert_paid_exactly_once(h)


@pytest.mark.parametrize(("crash", "left_status", "paid_before"), CRASH_POINTS[:2],
                         ids=[c[0] for c in CRASH_POINTS[:2]])
def test_a_run_recovered_after_the_reconciler_paid_does_not_pay_again(
        h: Harness, monkeypatch: pytest.MonkeyPatch, crash: str, left_status: RefundStatus,
        paid_before: int) -> None:
    """Both recoveries happen: the reconciler settles first, then the run is recovered."""
    run = approved_run_crashing(h, monkeypatch, crash)
    monkeypatch.undo()
    executor = ToolExecutor(default_registry(), clock=h.clock, gateway=h.gateway)
    reconcile_stuck_payouts(h.db, executor, clock=FrozenClock(h.clock.now()),
                            stale_after=dt.timedelta(0))
    h.llm.push(EXPLAINED)
    recovered = h.config().recover(h.db, run_id=run.id)
    assert recovered.status == RunStatus.COMPLETED, recovered.outcome
    assert_paid_exactly_once(h)
