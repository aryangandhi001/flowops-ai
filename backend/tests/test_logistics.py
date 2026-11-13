"""Simulated logistics and order cancellation (compensation)."""

import datetime as dt
from typing import Any

import factories as f
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock
from app.models import Order, User
from app.models.enums import OrderStatus, ToolExecutionStatus
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor

NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


@pytest.fixture
def call(db: Session) -> Any:
    executor = ToolExecutor(default_registry(), clock=FrozenClock(NOW))

    def _call(email: str, tool: str, **args: Any) -> Any:
        actor = db.scalar(select(User).where(User.email == email))
        assert actor is not None
        run = f.make_run(db, actor_user_id=actor.id)
        db.commit()
        return executor.execute(db, tool=tool, args=args, actor=actor, run_id=run.id,
                                policies=load_active_policies(db))
    return _call


ADMIN, REP = "admin@flowops.local", "sales.rep1@flowops.local"


def test_delivery_sets_the_timestamp_the_return_window_uses(call: Any, db: Session) -> None:
    assert call(ADMIN, "mark_order_shipped", order_number="ORD-1006").succeeded
    assert call(ADMIN, "mark_order_delivered", order_number="ORD-1006").succeeded
    order = db.scalar(select(Order).where(Order.order_number == "ORD-1006"))
    assert order is not None and order.status == OrderStatus.DELIVERED
    assert order.delivered_at == NOW


def test_cannot_deliver_before_shipping_or_without_permission(call: Any) -> None:
    skipped = call(ADMIN, "mark_order_delivered", order_number="ORD-1004")
    assert skipped.error_code == "INVALID_STATE_TRANSITION"
    assert call(REP, "mark_order_shipped", order_number="ORD-1004").status == \
        ToolExecutionStatus.UNAUTHORIZED


def test_paid_orders_are_not_cancelled(call: Any) -> None:
    # ORD-1004 is invoiced (INV-1004) with 50,000 paid.
    out = call("sales.manager1@flowops.local", "cancel_order", order_number="ORD-1004")
    assert out.status == ToolExecutionStatus.FAILED and out.error_code == "POLICY_DENIED"


def test_unpaid_created_order_can_be_cancelled(call: Any, db: Session) -> None:
    order = f.make_order(db)
    db.commit()
    out = call("sales.manager1@flowops.local", "cancel_order", order_number=order.order_number)
    assert out.succeeded and out.result["status"] == "cancelled"
