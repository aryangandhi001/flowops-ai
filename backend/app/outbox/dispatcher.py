"""Transactional-outbox dispatcher (ADR-0008; docs/architecture/01-architecture.md §9).

Life of an event: ``pending`` -> claimed (``processing``, attempts + 1, committed) -> handler runs
-> ``processed``; or ``failed`` with ``available_at`` pushed back exponentially; after
``MAX_ATTEMPTS`` failures -> ``dead`` plus an ``event_dead_lettered`` escalation.

* Claiming uses ``FOR UPDATE SKIP LOCKED`` so several workers never take the same event and never
  wait on each other.
* Handlers act as the ``system`` principal through the same ToolExecutor as humans, inside a child
  workflow run linked to the event (``trigger_event_id``), so every follow-up is authorized,
  idempotent and audited like any other write.
* Handlers must be idempotent: delivery is at-least-once (a crash after the handler commits but
  before the event is marked processed redelivers it). ``generate_invoice`` is idempotent by the
  unique ``invoices.order_id``.
"""

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.canonical import sha256_hex
from app.core.clock import Clock
from app.models import DomainEvent, User, WorkflowRun
from app.models.enums import EventStatus, RunChannel, RunStatus, SystemConfig, WorkflowType
from app.observability.logging import get_logger
from app.policies.engine import load_active_policies
from app.services.execution.states import DOMAIN_EVENT, RUN
from app.tools.executor import ToolExecutor, ToolOutcome

log = get_logger(__name__)

MAX_ATTEMPTS = 5
BASE_BACKOFF = dt.timedelta(seconds=30)
SYSTEM_EMAIL = "system@flowops.local"


@dataclass(frozen=True)
class HandlerOutcome:
    ok: bool
    detail: str = ""


EventHandler = Callable[["OutboxDispatcher", Session, DomainEvent, WorkflowRun], HandlerOutcome]


def handle_order_created(d: "OutboxDispatcher", session: Session, event: DomainEvent,
                         run: WorkflowRun) -> HandlerOutcome:
    from decimal import Decimal
    if Decimal(str(event.payload.get("total_amount", "0"))) <= 0:
        return HandlerOutcome(True, "zero-value order (replacement): nothing to invoice")
    out = d.call(session, run, "generate_invoice", {"order_number": event.payload["order_number"]})
    return HandlerOutcome(out.succeeded, out.detail or "")


def handle_payment_recorded(d: "OutboxDispatcher", session: Session, event: DomainEvent,
                            run: WorkflowRun) -> HandlerOutcome:
    """Allocate unambiguous payments; hold everything else for a human, with an escalation."""
    from app.services.finance import payments

    reference = event.payload["payment_reference"]
    payment = payments.payment_by_reference(session, reference)
    if payment.status != "unmatched":
        return HandlerOutcome(True, f"payment already {payment.status}")
    decision = payments.auto_match(session, payment, load_active_policies(session))
    session.rollback()                      # end the read-only snapshot before the tool call
    if decision.action == "allocate":
        out = d.call(session, run, "allocate_payment", {
            "payment_reference": reference, "invoice_number": decision.invoice_number,
            "amount": str(decision.amount)})
        return HandlerOutcome(out.succeeded, out.detail or decision.reason)
    status, reason_code = (("flagged_duplicate", "suspected_duplicate_payment")
                           if decision.action == "flag_duplicate"
                           else ("needs_review", "ambiguous_match"))
    flagged = d.call(session, run, "flag_payment", {
        "payment_reference": reference, "status": status, "reason": decision.reason})
    escalated = d.call(session, run, "escalate_case", {
        "entity_type": "payment", "entity_id": reference, "reason_code": reason_code,
        "assigned_role": "finance_analyst", "summary": decision.reason})
    return HandlerOutcome(flagged.succeeded and escalated.succeeded, decision.reason)


# What the queue entry says about a held enquiry. The visitor's words stay in the enquiry itself.
HELD = {
    "possible_duplicate": "its company resembles one you already have",
    "existing_company": "it names an existing company, but the sender is not known there",
    "known_contact": "its sender is already a contact of another company",
    "company_unclear": "its company name could not be read",
    "open_lead": "this company already has an open lead or deal for the product",
    "product_unavailable": "the product is no longer active",
    "below_minimum_score": "it scored below the minimum for a lead",
}
HELD_AS = {"company_unclear": "missing_information", "product_unavailable": "missing_information",
           "below_minimum_score": "low_confidence"}


def handle_enquiry_received(d: "OutboxDispatcher", session: Session, event: DomainEvent,
                            run: WorkflowRun) -> HandlerOutcome:
    """A website enquiry becomes a lead and a draft quote, or a case for the sales team."""
    reference = event.payload["reference"]
    out = d.call(session, run, "prepare_enquiry", {"reference": reference})
    if not out.succeeded or out.result is None:
        return HandlerOutcome(False, out.detail or "")
    reason = out.result["review_reason"]
    if out.result["status"] != "needs_review":
        return HandlerOutcome(True, f"{reference}: {out.result['status']}")
    held = d.call(session, run, "escalate_case", {
        "entity_type": "enquiry", "entity_id": reference,
        "reason_code": HELD_AS.get(reason, "possible_duplicate"), "assigned_role": "sales_rep",
        "summary": f"Website enquiry {reference} waits for you: {HELD[reason]}."})
    return HandlerOutcome(held.succeeded, held.detail or f"{reference}: held ({reason})")


DEFAULT_HANDLERS: dict[str, EventHandler] = {
    "order.created": handle_order_created,
    "payment.recorded": handle_payment_recorded,
    "enquiry.received": handle_enquiry_received,
}


class OutboxDispatcher:
    def __init__(self, executor: ToolExecutor, *, clock: Clock,
                 handlers: dict[str, EventHandler] | None = None) -> None:
        self.executor = executor
        self.clock = clock
        self.handlers = handlers or DEFAULT_HANDLERS

    def system_user(self, session: Session) -> User:
        user = session.scalar(select(User).where(User.email == SYSTEM_EMAIL))
        if user is None:
            raise RuntimeError("system principal is not seeded")
        return user

    def call(self, session: Session, run: WorkflowRun, tool: str, args: Any) -> ToolOutcome:
        return self.executor.execute(session, tool=tool, args=args, actor=self.system_user(session),
                                     run_id=run.id, policies=load_active_policies(session),
                                     plan_step=tool)

    # --- claiming --------------------------------------------------------------------------------

    def claim(self, session: Session, limit: int) -> list[int]:
        now = self.clock.now()
        events = session.scalars(
            select(DomainEvent)
            .where(DomainEvent.status.in_([EventStatus.PENDING, EventStatus.FAILED]),
                   DomainEvent.available_at <= now)
            .order_by(DomainEvent.id).limit(limit).with_for_update(skip_locked=True)).all()
        for event in events:
            DOMAIN_EVENT.apply(event, EventStatus.PROCESSING)
            event.attempts += 1
        ids = [e.id for e in events]
        session.commit()
        return ids

    # --- processing ------------------------------------------------------------------------------

    def dispatch_once(self, session: Session, *, limit: int = 20) -> int:
        """Claim and process up to ``limit`` due events. Returns how many were claimed."""
        ids = self.claim(session, limit)
        for event_id in ids:
            # each event's lines carry its id; the child run binds run_id when it is created
            with structlog.contextvars.bound_contextvars(event_id=event_id):
                self._process(session, event_id)
        return len(ids)

    def _process(self, session: Session, event_id: int) -> None:
        event = session.get(DomainEvent, event_id)
        assert event is not None
        handler = self.handlers.get(event.event_type)
        run = self._child_run(session, event)
        if handler is None:
            outcome = HandlerOutcome(False, f"no handler for {event.event_type}")
        else:
            try:
                outcome = handler(self, session, event, run)
            except Exception as exc:  # a handler bug must not stop the dispatcher
                session.rollback()
                log.error("outbox_handler_crashed", event_id=event_id, exc_info=exc)
                outcome = HandlerOutcome(False, f"handler crashed: {type(exc).__name__}")
        self._finish(session, event_id, run.id, outcome)

    def _child_run(self, session: Session, event: DomainEvent) -> WorkflowRun:
        system = self.system_user(session)
        text = f"{event.event_type} for {event.aggregate_type} {event.aggregate_id}"
        run = WorkflowRun(
            id=uuid.uuid4(), idempotency_key=f"event:{event.id}:attempt:{event.attempts}",
            request_hash=sha256_hex({"event": event.id, "attempt": event.attempts}),
            actor_user_id=system.id, system_config=SystemConfig.DIRECT, channel=RunChannel.EVENT,
            request_text=text, request_payload={"event_id": event.id},
            workflow_type=WorkflowType.CROSS, status=RunStatus.RECEIVED,
            trigger_event_id=event.id, started_at=self.clock.now())
        session.add(run)
        RUN.apply(run, RunStatus.RUNNING)
        session.commit()
        return run

    def _finish(self, session: Session, event_id: int, run_id: uuid.UUID,
                outcome: HandlerOutcome) -> None:
        event = session.get(DomainEvent, event_id, with_for_update=True, populate_existing=True)
        run = session.get(WorkflowRun, run_id)
        assert event is not None and run is not None
        now = self.clock.now()
        if outcome.ok:
            DOMAIN_EVENT.apply(event, EventStatus.PROCESSED)
            event.processed_at = now
            RUN.apply(run, RunStatus.COMPLETED)
        else:
            event.last_error = outcome.detail[:2000]
            DOMAIN_EVENT.apply(event, EventStatus.FAILED)
            if event.attempts >= MAX_ATTEMPTS:
                DOMAIN_EVENT.apply(event, EventStatus.DEAD)
            else:
                event.available_at = now + BASE_BACKOFF * 2 ** (event.attempts - 1)
            RUN.apply(run, RunStatus.FAILED)
            run.error_code = "EVENT_HANDLER_FAILED"
            run.error_detail = outcome.detail[:2000]
        run.finished_at = now
        run.outcome = {"event_id": event.id, "ok": outcome.ok, "detail": outcome.detail}
        session.commit()
        if event.status == EventStatus.DEAD:
            self.call(session, run, "escalate_case", {
                "entity_type": "domain_event", "entity_id": str(event.id),
                "reason_code": "event_dead_lettered", "assigned_role": "finance_manager",
                "summary": (f"{event.event_type} failed {event.attempts} times: "
                            f"{outcome.detail}")[:500]})
