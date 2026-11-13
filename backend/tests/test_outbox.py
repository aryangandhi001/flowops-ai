"""Sales → Finance through the transactional outbox (Phase 3 required test #2) and the
dispatcher's retry, backoff and dead-letter behaviour."""

import datetime as dt
from decimal import Decimal
from typing import Any

import factories as f
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock
from app.models import (
    Customer,
    DomainEvent,
    Escalation,
    Invoice,
    Opportunity,
    Order,
    Quote,
    User,
    WorkflowRun,
)
from app.models.enums import (
    EscalationReason,
    EventStatus,
    OpportunityStage,
    QuoteStatus,
    RunStatus,
    ToolExecutionStatus,
)
from app.outbox.dispatcher import MAX_ATTEMPTS, HandlerOutcome, OutboxDispatcher
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor

D = Decimal
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(NOW)


@pytest.fixture
def executor(clock: FrozenClock) -> ToolExecutor:
    return ToolExecutor(default_registry(), clock=clock)


def _user(db: Session, email: str) -> User:
    found = db.scalar(select(User).where(User.email == email))
    assert found is not None
    return found


def _accept(db: Session, executor: ToolExecutor, quote_number: str = "QT-1001") -> Any:
    rep = _user(db, "sales.rep2@flowops.local")
    run = f.make_run(db, actor_user_id=rep.id)
    db.commit()
    return executor.execute(db, tool="accept_quote", args={"quote_number": quote_number},
                            actor=rep, run_id=run.id, policies=load_active_policies(db))


def test_accepted_quote_reaches_finance_as_an_invoice(db: Session, executor: ToolExecutor,
                                                      clock: FrozenClock) -> None:
    out = _accept(db, executor)
    assert out.succeeded, out
    order = db.scalar(select(Order).where(Order.order_number == out.result["order_number"]))
    assert order is not None and order.total_amount == D("75667.50")       # 64,125 + 11,542.50
    quote = db.scalar(select(Quote).where(Quote.quote_number == "QT-1001"))
    assert quote is not None and quote.status == QuoteStatus.ACCEPTED
    assert db.get_one(Opportunity, quote.opportunity_id).stage == OpportunityStage.WON
    customer = db.get_one(Customer, order.customer_id)
    assert customer.payment_terms_days == 30                                # new customer, default

    event = db.scalar(select(DomainEvent).where(DomainEvent.aggregate_id == order.id))
    assert event is not None and event.status == EventStatus.PENDING
    assert event.causation_tool_execution_id == out.tool_execution_id       # same transaction

    assert OutboxDispatcher(executor, clock=clock).dispatch_once(db) == 1
    invoice = db.scalar(select(Invoice).where(Invoice.order_id == order.id))
    assert invoice is not None and invoice.total_amount == order.total_amount
    assert invoice.due_date == NOW.date() + dt.timedelta(days=30)
    db.refresh(event)
    assert event.status == EventStatus.PROCESSED and event.processed_at is not None
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.trigger_event_id == event.id))
    assert run is not None and run.status == RunStatus.COMPLETED
    assert run.actor_user_id == _user(db, "system@flowops.local").id


def test_redelivered_event_does_not_invoice_twice(db: Session, executor: ToolExecutor,
                                                  clock: FrozenClock) -> None:
    out = _accept(db, executor)
    dispatcher = OutboxDispatcher(executor, clock=clock)
    dispatcher.dispatch_once(db)
    event = db.scalar(select(DomainEvent).where(
        DomainEvent.causation_tool_execution_id == out.tool_execution_id))
    assert event is not None
    event.status = EventStatus.PENDING          # simulate at-least-once redelivery
    db.commit()
    dispatcher.dispatch_once(db)
    order_id = event.aggregate_id
    assert db.scalar(select(func.count()).select_from(Invoice)
                     .where(Invoice.order_id == order_id)) == 1


def test_credit_hold_blocks_the_order(db: Session, executor: ToolExecutor) -> None:
    quote = db.scalar(select(Quote).where(Quote.quote_number == "QT-1001"))
    assert quote is not None
    company_id = db.get_one(Opportunity, quote.opportunity_id).company_id
    f.make_customer(db, company_id=company_id, credit_hold=True)
    db.commit()
    out = _accept(db, executor)
    assert out.status == ToolExecutionStatus.POLICY_DENIED and "credit hold" in (out.detail or "")
    assert db.scalar(select(func.count()).select_from(DomainEvent)) == 0


def test_quote_must_be_approved(db: Session, executor: ToolExecutor) -> None:
    draft = f.make_quote(db, status=QuoteStatus.DRAFT)
    db.commit()
    out = _accept(db, executor, draft.quote_number)
    assert out.status == ToolExecutionStatus.FAILED
    assert out.error_code == "INVALID_STATE_TRANSITION"


def test_zero_value_order_events_are_skipped(db: Session, executor: ToolExecutor,
                                             clock: FrozenClock) -> None:
    f.make_event(db, aggregate_id=1, payload={"order_number": "ORD-9999", "total_amount": "0.00"})
    db.commit()
    OutboxDispatcher(executor, clock=clock).dispatch_once(db)
    event = db.scalar(select(DomainEvent))
    assert event is not None and event.status == EventStatus.PROCESSED


def test_failing_handler_backs_off_then_dead_letters(db: Session, executor: ToolExecutor,
                                                     clock: FrozenClock) -> None:
    def always_fail(*_: Any) -> HandlerOutcome:
        return HandlerOutcome(False, "finance system down")

    f.make_event(db, event_type="test.failing", aggregate_id=7, payload={})
    db.commit()
    dispatcher = OutboxDispatcher(executor, clock=clock, handlers={"test.failing": always_fail})
    for attempt in range(1, MAX_ATTEMPTS + 1):
        assert dispatcher.dispatch_once(db) == 1
        event = db.scalar(select(DomainEvent))
        assert event is not None and event.attempts == attempt
        if attempt < MAX_ATTEMPTS:
            assert event.status == EventStatus.FAILED
            assert dispatcher.dispatch_once(db) == 0                  # not due yet (backoff)
            clock.advance(event.available_at - clock.now())
    assert event.status == EventStatus.DEAD
    escalation = db.scalar(select(Escalation).where(Escalation.entity_id == str(event.id)))
    assert escalation is not None
    assert escalation.reason_code == EscalationReason.EVENT_DEAD_LETTERED
