"""``GET /metrics/summary``: an operational snapshot read from the database (Phase 7).

Everything here is already recorded for audit and evaluation, so the summary needs no separate
metrics store: run outcomes per configuration, tool executions by outcome and error code, the
human queues (pending approvals, open escalations), the outbox, and model calls (count, latency
percentiles, cost). Auditors and admins only, like the run traces.
"""

import datetime as dt
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.api.deps import ClockDep, SessionDep, require_permission
from app.core.canonical import to_jsonable
from app.core.clock import BUSINESS_TIMEZONE, Clock
from app.core.security import Permission
from app.models import (
    ApprovalRequest,
    DomainEvent,
    Escalation,
    LlmCall,
    ToolExecution,
    User,
    WorkflowRun,
)
from app.models.enums import EscalationStatus
from app.schemas.views import MetricsSummary

router = APIRouter(tags=["metrics"])
Auditor = Annotated[User, Depends(require_permission(Permission.AUDIT_READ))]


def _counts(session: Any, *columns: Any) -> list[dict[str, Any]]:
    rows = session.execute(select(*columns, func.count()).group_by(*columns)
                           .order_by(*columns)).all()
    names = [c.key for c in columns]
    return [{**dict(zip(names, (str(v) if v is not None else None for v in row[:-1]),
                        strict=True)), "count": row[-1]} for row in rows]


def business_today(clock: Clock) -> dt.date:
    return clock.now().astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()


def _runs_by_day(session: Any, today: dt.date, days: int = 14) -> list[dict[str, Any]]:
    """Runs started per business day (IST) and status, for the ``days`` days up to ``today``.
    ``today`` comes from the application clock, which also stamps runs' ``started_at``."""
    day = func.date(func.timezone(BUSINESS_TIMEZONE, WorkflowRun.started_at))
    since = today - dt.timedelta(days=days - 1)
    rows = session.execute(select(day, WorkflowRun.status, func.count())
                           .where(day >= since, day <= today).group_by(day, WorkflowRun.status)
                           .order_by(day, WorkflowRun.status)).all()
    return [{"day": d.isoformat(), "status": str(s), "n": n} for d, s, n in rows]


@router.get("/metrics/summary", response_model=MetricsSummary)
def summary(session: SessionDep, _user: Auditor, clock: ClockDep) -> dict[str, Any]:
    latency = session.execute(select(
        func.count(LlmCall.id),
        func.percentile_cont(0.5).within_group(LlmCall.latency_ms),
        func.percentile_cont(0.95).within_group(LlmCall.latency_ms),
        func.coalesce(func.sum(LlmCall.cost_usd), 0),
        func.coalesce(func.sum(LlmCall.input_tokens + LlmCall.output_tokens), 0))).one()
    body = {
        "generated_at": session.scalar(select(func.now())),
        "runs": _counts(session, WorkflowRun.system_config, WorkflowRun.status),
        "tool_executions": _counts(session, ToolExecution.status, ToolExecution.error_code),
        "approvals": _counts(session, ApprovalRequest.status),
        # open only (not resolved): the queue a person still has to work through
        "escalations_open": [{"reason_code": str(r), "count": n} for r, n in session.execute(
            select(Escalation.reason_code, func.count())
            .where(Escalation.status != EscalationStatus.RESOLVED)
            .group_by(Escalation.reason_code).order_by(Escalation.reason_code)).all()],
        "outbox": _counts(session, DomainEvent.status),
        "business_today": business_today(clock).isoformat(),
        "runs_by_day": _runs_by_day(session, business_today(clock)),
        "llm_calls": {"count": latency[0],
                      "latency_ms_p50": latency[1], "latency_ms_p95": latency[2],
                      "cost_usd": latency[3], "tokens": latency[4],
                      "by_purpose_status": _counts(session, LlmCall.purpose, LlmCall.status)},
    }
    out: dict[str, Any] = to_jsonable(body)
    return out
