"""Approval queue and decisions (docs/architecture/04-api-contracts.md §2.4).

Deciding is the *only* way an approval comes into existence, and it requires an authenticated
human JWT. Execution is a separate step: the requester (or the workflow) calls the same action
again, and the executor re-checks everything before consuming the approval.
"""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import ClockDep, CurrentUser, UnitSessionDep
from app.api.routes.actions import ExecutorDep
from app.api.routes.workflow_runs import ConfigADep, get_config_c
from app.approvals.service import APPROVER_PERMISSION, decide
from app.core.canonical import to_jsonable
from app.core.errors import ForbiddenError, NotFoundError
from app.core.security import Permission, Role, has_permission
from app.models import (
    ApprovalRequest,
    Company,
    Customer,
    Invoice,
    Opportunity,
    Quote,
    RefundRequest,
    User,
    WorkflowRun,
)
from app.models.enums import ApprovalStatus, SystemConfig
from app.schemas.views import ApprovalView, DecisionResult

router = APIRouter(tags=["approvals"])


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=1000)


def _subject(session: Session, a: ApprovalRequest) -> str | None:
    """What the approval is about, in the words people use: numbers and the company."""
    if a.entity_type == "refund_request":
        row = session.execute(
            select(RefundRequest.refund_number, Invoice.invoice_number, Company.name)
            .join(Invoice, RefundRequest.invoice_id == Invoice.id)
            .join(Customer, Invoice.customer_id == Customer.id)
            .join(Company, Customer.company_id == Company.id)
            .where(RefundRequest.id == a.entity_id)).first()
        return f"Refund {row[0]} · {row[1]} · {row[2]}" if row else None
    if a.entity_type == "quote":
        quote = session.execute(
            select(Quote.quote_number, Company.name)
            .join(Opportunity, Quote.opportunity_id == Opportunity.id)
            .join(Company, Opportunity.company_id == Company.id)
            .where(Quote.id == a.entity_id)).first()
        return f"Quote {quote[0]} · {quote[1]}" if quote else None
    if a.entity_type == "invoice":
        invoice = session.execute(
            select(Invoice.invoice_number, Company.name)
            .join(Customer, Invoice.customer_id == Customer.id)
            .join(Company, Customer.company_id == Company.id)
            .where(Invoice.id == a.entity_id)).first()
        return f"Credit note on {invoice[0]} · {invoice[1]}" if invoice else None
    return None


def _name(session: Session, user_id: int | None) -> str | None:
    return session.scalar(select(User.display_name).where(User.id == user_id)) if user_id else None


def _view(a: ApprovalRequest, session: Session | None = None) -> dict[str, Any]:
    names = ({"requested_by_name": _name(session, a.requested_by_user_id),
              "decided_by_name": _name(session, a.decided_by_user_id),
              "subject": _subject(session, a)} if session is not None else {})
    view: dict[str, Any] = to_jsonable({**names,
        "id": a.id, "status": a.status, "action_type": a.action_type,
        "entity_type": a.entity_type, "entity_id": a.entity_id, "amount": a.amount,
        "reason": a.reason, "policy_refs": a.policy_refs, "payload": a.payload,
        "required_role": a.required_role, "requested_by_user_id": a.requested_by_user_id,
        "requested_by_run_id": a.requested_by_run_id, "decided_by_user_id": a.decided_by_user_id,
        "decided_at": a.decided_at, "expires_at": a.expires_at, "executed_at": a.executed_at})
    return view


@router.get("/approvals", response_model=list[ApprovalView])
def list_approvals(session: UnitSessionDep, user: CurrentUser,
                   status: ApprovalStatus = ApprovalStatus.PENDING) -> list[dict[str, Any]]:
    """Only approvals the caller's role could decide."""
    rows = session.scalars(select(ApprovalRequest).where(ApprovalRequest.status == status)
                           .order_by(ApprovalRequest.created_at)).all()
    return [_view(a, session) for a in rows
            if has_permission(user.role, APPROVER_PERMISSION[a.action_type])]


@router.get("/approvals/{approval_id}", response_model=ApprovalView)
def get_approval(approval_id: uuid.UUID, session: UnitSessionDep,
                 user: CurrentUser) -> dict[str, Any]:
    """The requester, a role that may decide it, or an auditor (the same people who can find it in
    the queue or the run trace); the frozen payload is business data."""
    approval = session.get(ApprovalRequest, approval_id)
    if approval is None:
        raise NotFoundError("approval request not found")
    if not (approval.requested_by_user_id == user.id
            or has_permission(user.role, APPROVER_PERMISSION[approval.action_type])
            or has_permission(user.role, Permission.AUDIT_READ) or user.role == Role.ADMIN):
        raise ForbiddenError("only the requester, an approver or an auditor can view this")
    return _view(approval, session)


@router.post("/approvals/{approval_id}/decision", response_model=DecisionResult)
def decide_approval(approval_id: uuid.UUID, body: DecisionBody, session: UnitSessionDep,
                    user: CurrentUser, clock: ClockDep, config_a: ConfigADep,
                    request: Request, executor: ExecutorDep) -> dict[str, Any]:
    approval = decide(session, approval_id=approval_id, decider=user, decision=body.decision,
                      note=body.note, clock=clock)
    session.commit()
    view = _view(approval, session)
    # The requesting run is resumed inline (04 §2.4). Resuming carries no authority: the
    # executor re-reads this approval and re-runs every guard.
    run_id = approval.requested_by_run_id
    run = session.get(WorkflowRun, run_id) if run_id else None
    if run is not None and run.status == "awaiting_approval" and run.system_config in (
            SystemConfig.DETERMINISTIC, SystemConfig.FLOWOPS):
        resumed = (config_a.resume(session, run_id=run.id)
                   if run.system_config == SystemConfig.DETERMINISTIC
                   else get_config_c(request, executor, clock).resume(session, run_id=run.id))
        view["run"] = {"id": str(resumed.id), "status": resumed.status,
                       "outcome": to_jsonable(resumed.outcome)}
    return view
