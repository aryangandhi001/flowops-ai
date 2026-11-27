"""Stuck-payout reconciler (ADR-0007; docs/architecture/01-architecture.md §8.3).

A refund in ``processing`` means "we may have paid": the gateway call happened or was about to,
but the final commit did not. Re-running ``settle_refund`` as the ``system`` principal calls the
gateway again with the same idempotency key (``payout:{refund_number}``); the gateway returns the
original payout if there was one, and the refund is completed without paying twice.

Manual payout mode (gap P2): FlowOps moves no money, so a refund in ``processing`` usually just
waits for finance to pay it from the bank and record the UTR. Re-running ``settle_refund`` on it
every few minutes would only fill the run list. So the reconciler settles only refunds whose payout
is already recorded (a crash between recording and settling; normally both commit together), and
raises **one** ``payout_overdue`` escalation for finance managers when a refund has waited longer
than ``FLOWOPS_PAYOUT_OVERDUE_HOURS``. "One" holds across statuses: once acknowledged or resolved,
the same refund is not escalated again (the payout queue in Finance still shows it).

Staleness is judged with the *database* clock (``now()``), because ``updated_at`` is written by
the database; mixing it with the application clock caused a bug once already (DEVLOG).
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.canonical import sha256_hex
from app.core.clock import Clock
from app.models import Escalation, RefundPayout, RefundRequest, User, WorkflowRun
from app.models.enums import (
    EscalationReason,
    RefundStatus,
    RunChannel,
    RunStatus,
    SystemConfig,
    WorkflowType,
)
from app.policies.engine import load_active_policies
from app.services.execution.states import RUN
from app.tools.executor import ToolExecutor

STALE_AFTER = dt.timedelta(minutes=5)
OVERDUE_AFTER = dt.timedelta(hours=48)          # FLOWOPS_PAYOUT_OVERDUE_HOURS in the worker
SYSTEM_EMAIL = "system@flowops.local"


@dataclass(frozen=True)
class ReconcileReport:
    examined: int
    settled: list[str]
    still_stuck: list[str]
    awaiting_payout: list[str] = field(default_factory=list)   # manual mode, not yet paid
    escalated: list[str] = field(default_factory=list)         # manual mode, newly overdue


def _system_run(session: Session, system: User, clock: Clock, text: str) -> WorkflowRun:
    run = WorkflowRun(id=uuid.uuid4(), request_hash=sha256_hex({"reconcile": text}),
                      actor_user_id=system.id, system_config=SystemConfig.DIRECT,
                      channel=RunChannel.EVENT, request_text=text,
                      workflow_type=WorkflowType.FINANCE, status=RunStatus.RECEIVED,
                      started_at=clock.now())
    session.add(run)
    RUN.apply(run, RunStatus.RUNNING)
    session.commit()
    return run


def _finish(session: Session, run_id: uuid.UUID, clock: Clock, ok: bool,
            outcome: dict[str, object]) -> None:
    run = session.get_one(WorkflowRun, run_id)
    RUN.apply(run, RunStatus.COMPLETED if ok else RunStatus.FAILED)
    run.finished_at = max(clock.now(), run.started_at)
    run.outcome = outcome
    session.commit()


def reconcile_stuck_payouts(session: Session, executor: ToolExecutor, *, clock: Clock,
                            stale_after: dt.timedelta = STALE_AFTER,
                            overdue_after: dt.timedelta = OVERDUE_AFTER) -> ReconcileReport:
    manual = bool(getattr(executor.gateway, "manual", False))
    rows = session.execute(select(
        RefundRequest.refund_number, RefundPayout.id.isnot(None),
        RefundRequest.updated_at <= func.now() - overdue_after)
        .outerjoin(RefundPayout, RefundPayout.refund_request_id == RefundRequest.id)
        .where(RefundRequest.status == RefundStatus.PROCESSING,
               RefundRequest.updated_at <= func.now() - stale_after)
        .order_by(RefundRequest.id)).all()
    waiting = [n for n, recorded, _ in rows if manual and not recorded]
    overdue = [n for n, recorded, late in rows if manual and not recorded and late]
    already = set(session.scalars(select(Escalation.entity_id).where(
        Escalation.entity_type == "refund_request",
        Escalation.reason_code == EscalationReason.PAYOUT_OVERDUE,
        Escalation.entity_id.in_(overdue)))) if overdue else set()
    session.rollback()
    system = session.scalar(select(User).where(User.email == SYSTEM_EMAIL))
    if system is None:
        raise RuntimeError("system principal is not seeded")
    settled: list[str] = []
    stuck: list[str] = []
    for number, _, _ in rows:
        if number in waiting:
            continue
        run = _system_run(session, system, clock, f"reconcile payout {number}")
        out = executor.execute(session, tool="settle_refund", args={"refund_number": number},
                               actor=system, run_id=run.id, policies=load_active_policies(session),
                               plan_step="reconcile")
        _finish(session, run.id, clock, out.succeeded, {
            "refund_number": number, "tool_status": out.status.value, "detail": out.detail})
        (settled if out.succeeded else stuck).append(number)
    escalated: list[str] = []
    for number in overdue:
        if number in already:
            continue
        run = _system_run(session, system, clock, f"payout overdue {number}")
        out = executor.execute(session, tool="escalate_case", args={
            "entity_type": "refund_request", "entity_id": number,
            "reason_code": EscalationReason.PAYOUT_OVERDUE, "assigned_role": "finance_manager",
            "summary": (f"Refund {number} was approved more than "
                        f"{overdue_after.total_seconds() / 3600:g} h ago and no bank payout "
                        "is recorded. Pay it and record the UTR in Finance > Refunds.")},
            actor=system, run_id=run.id, policies=load_active_policies(session),
            plan_step="payout_overdue")
        _finish(session, run.id, clock, out.succeeded, {
            "refund_number": number, "tool_status": out.status.value, "detail": out.detail})
        if out.succeeded:
            escalated.append(number)
    return ReconcileReport(len(rows), settled, stuck, waiting, escalated)
