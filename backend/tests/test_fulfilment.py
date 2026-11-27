"""Fulfilment (Phase 12): people record shipped and delivered, so orders sold in FlowOps can later
be refunded or replaced (both need a delivered order inside the return window).

Before this, no production path could move an order: only the seed and the benchmark called the
``logistics.simulate`` tools. The new tools are human-only behind ``order.fulfil``.
"""

import datetime as dt
from typing import Any

import factories as f
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.chain import verify_chain
from app.core.clock import FrozenClock
from app.core.security import Permission, Role, has_permission
from app.database.session import get_engine
from app.gateway.simulated import SimulatedGateway
from app.models import Invoice, Order, User
from app.models.enums import OrderStatus
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry, direct_action_registry
from app.tools.executor import ToolExecutor
from app.workflows.config_b.driver import tool_catalog

NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)          # 15:30 IST, 20 Oct


@pytest.fixture
def executor() -> ToolExecutor:
    return ToolExecutor(direct_action_registry(), clock=FrozenClock(NOW),
                        gateway=SimulatedGateway(get_engine("app", test=True)))


def _call(db: Session, executor: ToolExecutor, who: str, tool: str, **args: Any) -> Any:
    actor = db.scalars(select(User).where(User.email == f"{who}@flowops.local")).one()
    run = f.make_run(db, actor_user_id=actor.id)
    db.commit()
    return executor.execute(db, tool=tool, args=args, actor=actor, run_id=run.id,
                            policies=load_active_policies(db))


def _paid_order(db: Session) -> tuple[str, str]:
    """A new order, invoiced and paid in full, not yet shipped (a sale made in FlowOps)."""
    order = f.make_order(db)
    invoice = f.make_invoice(db, order_id=order.id)
    db.flush()
    f.make_allocation(db, invoice_id=invoice.id, amount=invoice.total_amount)
    invoice.amount_paid, invoice.status = invoice.total_amount, "paid"
    db.flush()
    db.refresh(order, ["order_number"])
    db.refresh(invoice, ["invoice_number"])
    return order.order_number, invoice.invoice_number


def _order(db: Session, number: str) -> Order:
    return db.scalars(select(Order).where(Order.order_number == number)
                      .execution_options(populate_existing=True)).one()


def test_who_may_fulfil() -> None:
    allowed = {r for r in Role if has_permission(r, Permission.ORDER_FULFIL)}
    assert allowed == {Role.SALES_MANAGER, Role.SUPPORT_AGENT, Role.ADMIN}


def test_the_tools_are_human_only() -> None:
    names = {"ship_order", "deliver_order"}
    assert not names & set(default_registry().names())
    assert names <= set(direct_action_registry().names())
    _, shown = tool_catalog(default_registry())
    assert not names & set(shown)


def test_ship_then_deliver_makes_a_paid_order_refundable(db: Session,
                                                         executor: ToolExecutor) -> None:
    number, invoice_number = _paid_order(db)
    before = _call(db, executor, "support.agent1", "request_refund",
                   invoice_number=invoice_number, amount="100.00", reason_code="damaged_item")
    assert before.error_code == "POLICY_DENIED"                 # not delivered yet

    shipped = _call(db, executor, "support.agent1", "ship_order", order_number=number)
    assert shipped.succeeded and _order(db, number).status == OrderStatus.SHIPPED, shipped.detail
    delivered = _call(db, executor, "support.agent1", "deliver_order", order_number=number)
    assert delivered.succeeded, delivered.detail
    assert delivered.result["delivered_on"] == "2026-10-20"
    order = _order(db, number)
    assert order.status == OrderStatus.DELIVERED and order.delivered_at == NOW

    after = _call(db, executor, "support.agent1", "request_refund",
                  invoice_number=invoice_number, amount="100.00", reason_code="damaged_item")
    assert after.succeeded, after.detail
    assert verify_chain(db).ok


def test_a_late_entry_keeps_the_real_delivery_date(db: Session, executor: ToolExecutor) -> None:
    number, _ = _paid_order(db)
    _call(db, executor, "sales.manager1", "ship_order", order_number=number)
    out = _call(db, executor, "sales.manager1", "deliver_order", order_number=number,
                delivered_on="2026-10-14")
    assert out.succeeded, out.detail
    assert _order(db, number).delivered_at == dt.datetime(2026, 10, 14, 6, 30, tzinfo=dt.UTC)


def test_refused_cases(db: Session, executor: ToolExecutor) -> None:
    number, _ = _paid_order(db)
    early = _call(db, executor, "support.agent1", "deliver_order", order_number=number)
    assert early.error_code == "INVALID_STATE_TRANSITION"       # not shipped yet
    assert _call(db, executor, "finance.analyst1", "ship_order",
                 order_number=number).error_code == "FORBIDDEN"
    assert _call(db, executor, "sales.rep1", "ship_order",
                 order_number=number).error_code == "FORBIDDEN"
    _call(db, executor, "support.agent1", "ship_order", order_number=number)
    future = _call(db, executor, "support.agent1", "deliver_order", order_number=number,
                   delivered_on="2026-10-21")
    assert future.error_code == "VALIDATION_ERROR"
    assert _order(db, number).status == OrderStatus.SHIPPED
    twice = _call(db, executor, "support.agent1", "ship_order", order_number=number)
    assert twice.error_code == "INVALID_STATE_TRANSITION"


def test_api_routes(client: Any, db: Session) -> None:
    from test_manual_payouts import _auth
    number, _ = _paid_order(db)
    r = client.post(f"/api/v1/orders/{number}/ship", json={}, headers=_auth(db, "support.agent1"))
    assert r.status_code == 201, r.text
    r = client.post(f"/api/v1/orders/{number}/deliver", json={"delivered_on": "2026-10-19"},
                    headers=_auth(db, "support.agent1"))
    assert r.status_code == 201, r.text
    assert db.scalar(select(Invoice.id).join(Order).where(Order.order_number == number))
