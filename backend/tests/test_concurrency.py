"""Concurrency against real PostgreSQL, with real threads and separate connections.

Unlike the rest of the suite, these tests must **commit**: two transactions cannot race inside one
rolled-back test transaction. Committed rows would leak into other tests (the application role
cannot delete them, and audit rows cannot be deleted at all), so this module runs in its **own
scratch database**, migrated and seeded from scratch and dropped afterwards.
"""

import datetime as dt
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import factories as f
import pytest
from conftest import migrate
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.orm import Session

from app.approvals.service import decide
from app.core.clock import FrozenClock
from app.core.config import Settings
from app.database.session import session_scope
from app.models import ApprovalRequest, Invoice, Order, PaymentAllocation, RefundRequest, User
from app.models.enums import (
    ApprovalStatus,
    InvoiceStatus,
    OrderStatus,
    RefundStatus,
    ToolExecutionStatus,
)
from app.policies.engine import load_active_policies
from app.seed.loader import seed_database
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor, ToolOutcome

D = Decimal
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)
CLOCK = FrozenClock(NOW)


SCRATCH_DB = "flowops_concurrency_scratch"
_engine: Engine | None = None


@pytest.fixture(scope="module", autouse=True)
def scratch_database(settings: Settings) -> Iterator[None]:
    global _engine
    admin = create_engine(settings.database_url(role="owner").set(database="postgres"),
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {SCRATCH_DB}"))
    owner = create_engine(settings.database_url(role="owner").set(database=SCRATCH_DB))
    migrate(owner)
    with session_scope(owner) as s:
        seed_database(s)
    _engine = create_engine(settings.database_url(role="app").set(database=SCRATCH_DB))
    try:
        yield
    finally:
        _engine.dispose()
        owner.dispose()
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)"))
        admin.dispose()


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False, autoflush=False)


def _user(s: Session, email: str) -> User:
    found = s.scalar(select(User).where(User.email == email))
    assert found is not None
    return found


def _race(workers: list[Callable[[Session], ToolOutcome]]) -> list[ToolOutcome]:
    """Run each worker in its own thread and session, released together by a barrier."""
    barrier = threading.Barrier(len(workers))
    results: list[Any] = [None] * len(workers)

    def run(i: int) -> None:
        with _session() as s:
            barrier.wait()
            try:
                results[i] = workers[i](s)
            except Exception as exc:  # surface errors in the main thread
                results[i] = exc

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(workers))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    for r in results:
        if isinstance(r, Exception):
            raise r
    return results


def _execute(s: Session, email: str, tool: str, args: dict[str, Any], step: str) -> ToolOutcome:
    actor = _user(s, email)
    run = f.make_run(s, actor_user_id=actor.id)
    s.commit()
    return ToolExecutor(default_registry(), clock=CLOCK).execute(
        s, tool=tool, args=args, actor=actor, run_id=run.id, policies=load_active_policies(s),
        plan_step=step)


@dataclass(frozen=True)
class PaymentRace:
    statuses: list[ToolExecutionStatus]
    loser_code: str | None
    amount_paid: Decimal
    allocations: int


def _payment_race() -> PaymentRace:
    """Two 1,000.00 payments race to the same 1,180.00 invoice."""
    with _session() as s:
        invoice = f.make_invoice(s)                               # 1,180.00 outstanding
        customer_id = invoice.customer_id
        p1 = f.make_payment(s, customer_id=customer_id, amount=D("1000.00"))
        p2 = f.make_payment(s, customer_id=customer_id, amount=D("1000.00"))
        s.commit()
        refs = [p1.payment_reference, p2.payment_reference]
        s.refresh(invoice, ["invoice_number"])
        number = invoice.invoice_number

    outcomes = _race([
        lambda sess, ref=ref: _execute(sess, "finance.analyst1@flowops.local", "allocate_payment",
                                       {"payment_reference": ref, "invoice_number": number,
                                        "amount": "1000.00"}, "race")
        for ref in refs])
    loser = next((o for o in outcomes if not o.succeeded), None)
    with _session() as s:
        inv = s.scalar(select(Invoice).where(Invoice.invoice_number == number))
        assert inv is not None
        allocations = len(s.scalars(select(PaymentAllocation)
                                    .where(PaymentAllocation.invoice_id == inv.id)).all())
        return PaymentRace(sorted(o.status for o in outcomes),
                           loser.error_code if loser else None, inv.amount_paid, allocations)


# What a correct system does: one wins, the other is refused for a *business* reason.
SAFE = PaymentRace([ToolExecutionStatus.FAILED, ToolExecutionStatus.SUCCEEDED],
                   "VALIDATION_ERROR", D("1000.00"), 1)


def test_two_payments_racing_for_one_invoice_cannot_overpay_it() -> None:
    assert _payment_race() == SAFE                    # only 180.00 left for the loser


def test_negative_control_without_the_invoice_lock_the_race_test_fails(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Proves the test above can fail: drop the row lock and hold both transactions between
    their read and their write. The second writer then no longer gets the clean business refusal
    (it hits the version check or a constraint instead, or both allocations go through)."""
    from app.services.finance import refunds

    original = refunds.invoice_by_number

    def unlocked(session: Session, number: str, *, lock: bool = False) -> Invoice:
        invoice = original(session, number, lock=False)
        time.sleep(0.3)                               # both read before either writes
        return invoice

    monkeypatch.setattr(refunds, "invoice_by_number", unlocked)
    observed = _payment_race()
    print(f"negative control observed: {observed}")   # visible with -s
    assert observed != SAFE, observed
    assert observed.amount_paid <= D("1180.00")       # the database still refuses an overpayment


def test_one_approval_cannot_be_executed_twice_concurrently() -> None:
    agent, manager = "support.agent1@flowops.local", "finance.manager1@flowops.local"
    with _session() as s:
        order = f.make_order(s, status=OrderStatus.DELIVERED,
                             delivered_at=NOW - dt.timedelta(days=2), total_amount=D("23600.00"),
                             subtotal=D("20000.00"), tax_amount=D("3600.00"))
        invoice = f.make_invoice(s, order_id=order.id, subtotal=D("20000.00"),
                                 tax_amount=D("3600.00"), total_amount=D("23600.00"),
                                 amount_paid=D("23600.00"), status=InvoiceStatus.PAID)
        s.commit()
        s.refresh(invoice, ["invoice_number"])
        number = invoice.invoice_number

    with _session() as s:
        requested = _execute(s, agent, "request_refund", {
            "invoice_number": number, "amount": "15000.00", "reason_code": "damaged_item"}, "r")
        assert requested.succeeded, requested
        refund_number = requested.result["refund_number"]
        gated = _execute(s, agent, "process_refund", {"refund_number": refund_number}, "p")
        assert gated.status == ToolExecutionStatus.APPROVAL_REQUIRED
        assert gated.approval_request_id is not None
        decide(s, approval_id=gated.approval_request_id, decider=_user(s, manager),
               decision="approve", note=None, clock=CLOCK)
        s.commit()
        approval_id = gated.approval_request_id

    outcomes = _race([
        lambda sess, step=step: _execute(sess, agent, "process_refund",
                                         {"refund_number": refund_number}, step)
        for step in ("x1", "x2")])

    assert sum(o.succeeded for o in outcomes) == 1, outcomes
    with _session() as s:
        approval = s.get(ApprovalRequest, approval_id)
        assert approval is not None and approval.status == ApprovalStatus.EXECUTED
        refund = s.scalar(select(RefundRequest).where(RefundRequest.refund_number
                                                      == refund_number))
        assert refund is not None and refund.status == RefundStatus.PROCESSING
        assert s.get(Order, order.id) is not None
