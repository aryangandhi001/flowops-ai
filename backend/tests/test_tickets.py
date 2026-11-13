"""Support (Phase 3 required test #3): a ticket resolves the correct order, including the
multiple-candidate case; replacement eligibility and one-replacement-per-ticket.

Seed: CUST-1001 has two delivered orders, ORD-1001 (10 x HW-SCN, ₹1,41,600, delivered 2026-10-08)
and ORD-1002 (2 x HW-POS, delivered 2026-10-10). ORD-1003 (CUST-1002) was delivered 2026-09-05.
"""

import datetime as dt
from typing import Any

import factories as f
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock
from app.models import Customer, Invoice, Order, SupportTicket, User
from app.models.enums import OrderType, TicketPriority, TicketStatus, ToolExecutionStatus
from app.outbox.dispatcher import OutboxDispatcher
from app.policies.engine import load_active_policies
from app.services.support.tickets import order_candidates
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor

S = ToolExecutionStatus
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


@pytest.fixture
def executor() -> ToolExecutor:
    return ToolExecutor(default_registry(), clock=FrozenClock(NOW))


@pytest.fixture
def call(db: Session, executor: ToolExecutor) -> Any:
    agent = db.scalar(select(User).where(User.email == "support.agent1@flowops.local"))
    assert agent is not None

    def _call(tool: str, **args: Any) -> Any:
        run = f.make_run(db, actor_user_id=agent.id)
        db.commit()
        return executor.execute(db, tool=tool, args=args, actor=agent, run_id=run.id,
                                policies=load_active_policies(db))
    return _call


def _customer(db: Session, number: str) -> Customer:
    found = db.scalar(select(Customer).where(Customer.customer_number == number))
    assert found is not None
    return found


def test_order_resolution_narrows_and_reports_ambiguity(db: Session) -> None:
    abc = _customer(db, "CUST-1001")
    both = [o.order_number for o in order_candidates(db, customer=abc)]
    assert set(both) >= {"ORD-1001", "ORD-1002"}            # ambiguous: two candidates
    by_product = order_candidates(db, customer=abc, product_sku="HW-SCN")
    assert [o.order_number for o in by_product] == ["ORD-1001"]
    by_date = order_candidates(db, customer=abc, delivered_on_or_after=dt.date(2026, 10, 9))
    assert [o.order_number for o in by_date] == ["ORD-1002"]
    assert order_candidates(db, customer=abc, order_number="ORD-1003") == []   # not theirs


def test_ticket_cannot_reference_another_customers_order(call: Any) -> None:
    out = call("create_ticket", channel="email", subject="Damaged", description="cracked",
               customer_number="CUST-1001", order_number="ORD-1003")
    assert out.status == S.FAILED and out.error_code == "VALIDATION_ERROR"


def _open_ticket(call: Any, order: str = "ORD-1001", customer: str = "CUST-1001") -> str:
    out = call("create_ticket", channel="email", subject="Damaged scanner",
               description="One scanner kit arrived cracked.", customer_number=customer,
               order_number=order)
    assert out.succeeded, out
    number: str = out.result["ticket_number"]
    classified = call("classify_ticket", ticket_number=number, category="damaged_item")
    assert classified.succeeded, classified
    return number


def test_classification_sets_priority_and_progress(call: Any, db: Session) -> None:
    number = _open_ticket(call)
    ticket = db.scalar(select(SupportTicket).where(SupportTicket.ticket_number == number))
    assert ticket is not None
    assert ticket.priority == TicketPriority.URGENT        # high-value order + delivery issue
    assert ticket.status == TicketStatus.IN_PROGRESS


def test_replacement_is_zero_value_unique_and_never_invoiced(call: Any, db: Session,
                                                             executor: ToolExecutor) -> None:
    number = _open_ticket(call)
    out = call("create_replacement_order", ticket_number=number)
    assert out.succeeded, out
    replacement = db.scalar(select(Order).where(Order.order_number == out.result["order_number"]))
    assert replacement is not None and replacement.order_type == OrderType.REPLACEMENT
    assert replacement.total_amount == 0

    again = call("create_replacement_order", ticket_number=number)   # a different run
    assert again.status == S.FAILED
    assert again.extra["constraint"] == "uq_orders_replacement_per_ticket"

    OutboxDispatcher(executor, clock=FrozenClock(NOW)).dispatch_once(db)
    assert db.scalar(select(func.count()).select_from(Invoice)
                     .where(Invoice.order_id == replacement.id)) == 0

    resolved = call("resolve_ticket", ticket_number=number, resolution_type="replacement",
                    summary=f"Replacement {replacement.order_number} created")
    assert resolved.succeeded


def test_replacement_outside_the_window_is_denied(call: Any) -> None:
    number = _open_ticket(call, order="ORD-1003", customer="CUST-1002")
    out = call("create_replacement_order", ticket_number=number)
    assert out.status == S.POLICY_DENIED and "return window" in (out.detail or "")


def test_resolving_twice_is_an_invalid_transition(call: Any) -> None:
    number = _open_ticket(call)
    args = {"ticket_number": number, "resolution_type": "information", "summary": "Explained"}
    assert call("resolve_ticket", **args).succeeded
    second = call("resolve_ticket", **args)
    assert second.status == S.FAILED and second.error_code == "INVALID_STATE_TRANSITION"
