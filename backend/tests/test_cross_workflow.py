"""Cross-workflow consistency (Phase 3 required test #10): Sales → Finance → Support → Finance,
with the global invariant checker run before and after."""

import datetime as dt
from decimal import Decimal
from typing import Any

import factories as f
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock
from app.database.session import get_engine
from app.evaluation.invariants import check_all
from app.gateway.simulated import SimulatedGateway
from app.models import Customer, Invoice, Order, User
from app.models.enums import InvoiceStatus
from app.outbox.dispatcher import OutboxDispatcher
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor

NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


def test_quote_to_cash_to_refund_keeps_every_invariant(db: Session) -> None:
    assert check_all(db) == []                                   # the seed world is consistent
    clock = FrozenClock(NOW)
    executor = ToolExecutor(default_registry(), clock=clock,
                            gateway=SimulatedGateway(get_engine("app", test=True)))
    dispatcher = OutboxDispatcher(executor, clock=clock)

    def as_user(email: str) -> Any:
        actor = db.scalar(select(User).where(User.email == email))
        assert actor is not None

        def call(tool: str, **args: Any) -> Any:
            run = f.make_run(db, actor_user_id=actor.id)
            db.commit()
            out = executor.execute(db, tool=tool, args=args, actor=actor, run_id=run.id,
                                   policies=load_active_policies(db))
            assert out.succeeded, out
            return out.result
        return call

    sales = as_user("sales.rep2@flowops.local")
    finance = as_user("finance.analyst1@flowops.local")
    support = as_user("support.agent1@flowops.local")

    # Sales: accept the quote -> order + event; the worker invoices it.
    order_number = sales("accept_quote", quote_number="QT-1001")["order_number"]
    dispatcher.dispatch_once(db)
    order = db.scalar(select(Order).where(Order.order_number == order_number))
    assert order is not None
    invoice = db.scalar(select(Invoice).where(Invoice.order_id == order.id))
    assert invoice is not None
    customer = db.get_one(Customer, order.customer_id)

    # Finance: the customer pays in full, naming the invoice; the worker allocates it.
    finance("record_payment", payment_reference="HDFC-NEFT-77777", amount="75667.50",
            received_at=NOW.isoformat(), payer_name="Vistara Hospitality", method="bank_transfer",
            customer_number=customer.customer_number, memo=f"Payment {invoice.invoice_number}")
    dispatcher.dispatch_once(db)
    db.refresh(invoice)
    assert invoice.status == InvoiceStatus.PAID

    # Support + Finance: a refund on another customer's delivered order, end to end.
    ticket = support("create_ticket", channel="email", subject="Cracked scanner",
                     description="One kit cracked", customer_number="CUST-1001",
                     order_number="ORD-1001")["ticket_number"]
    support("classify_ticket", ticket_number=ticket, category="damaged_item")
    refund = support("request_refund", invoice_number="INV-1001", amount="7080.00",
                     reason_code="damaged_item", ticket_number=ticket)["refund_number"]
    support("process_refund", refund_number=refund)
    support("settle_refund", refund_number=refund)
    support("resolve_ticket", ticket_number=ticket, resolution_type="refund",
            summary=f"Refund {refund} paid")

    assert check_all(db) == []
    inv1001 = db.scalar(select(Invoice).where(Invoice.invoice_number == "INV-1001"))
    assert inv1001 is not None and inv1001.amount_refunded == Decimal("7080.00")
