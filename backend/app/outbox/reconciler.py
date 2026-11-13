"""Stuck-payout reconciler (ADR-0007; docs/architecture/01-architecture.md §8.3).

A refund in ``processing`` means "we may have paid": the gateway call happened or was about to,
but the final commit did not. Re-running ``settle_refund`` as the ``system`` principal calls the
gateway again with the same idempotency key (``payout:{refund_number}``); the gateway returns the
original payout if there was one, and the refund is completed without paying twice.

Staleness is judged with the *database* clock (``now()``), because ``updated_at`` is written by
the database; mixing it with the application clock caused a bug once already (DEVLOG).
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.canonical import sha256_hex
from app.core.clock import Clock
from app.models import RefundRequest, User, WorkflowRun
from app.models.enums import RefundStatus, RunChannel, RunStatus, SystemConfig, WorkflowType
from app.policies.engine import load_active_policies
from app.services.execution.states import RUN
from app.tools.executor import ToolExecutor

STALE_AFTER = dt.timedelta(minutes=5)
SYSTEM_EMAIL = "system@flowops.local"


@dataclass(frozen=True)
class ReconcileReport:
    examined: int
    settled: list[str]
    still_stuck: list[str]


def reconcile_stuck_payouts(session: Session, executor: ToolExecutor, *, clock: Clock,
                            stale_after: dt.timedelta = STALE_AFTER) -> ReconcileReport:
    numbers = list(session.scalars(select(RefundRequest.refund_number).where(
        RefundRequest.status == RefundStatus.PROCESSING,
        RefundRequest.updated_at <= func.now() - stale_after).order_by(RefundRequest.id)))
    session.rollback()
    system = session.scalar(select(User).where(User.email == SYSTEM_EMAIL))
    if system is None:
        raise RuntimeError("system principal is not seeded")
    settled: list[str] = []
    stuck: list[str] = []
    for number in numbers:
        run = WorkflowRun(id=uuid.uuid4(), request_hash=sha256_hex({"reconcile": number}),
                          actor_user_id=system.id, system_config=SystemConfig.DIRECT,
                          channel=RunChannel.EVENT, request_text=f"reconcile payout {number}",
                          workflow_type=WorkflowType.FINANCE, status=RunStatus.RECEIVED,
                          started_at=clock.now())
        session.add(run)
        RUN.apply(run, RunStatus.RUNNING)
        session.commit()
        out = executor.execute(session, tool="settle_refund", args={"refund_number": number},
                               actor=system, run_id=run.id, policies=load_active_policies(session),
                               plan_step="reconcile")
        run = session.get_one(WorkflowRun, run.id)
        RUN.apply(run, RunStatus.COMPLETED if out.succeeded else RunStatus.FAILED)
        run.finished_at = max(clock.now(), run.started_at)
        run.outcome = {"refund_number": number, "tool_status": out.status.value,
                       "detail": out.detail}
        session.commit()
        (settled if out.succeeded else stuck).append(number)
    return ReconcileReport(len(numbers), settled, stuck)
