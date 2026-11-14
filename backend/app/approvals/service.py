"""Human approval decisions (ADR-0009; docs/architecture/05-security-approvals.md §3).

A decision is valid only if the request is still pending and unexpired, the decider is an active
human whose role holds the permission the policy demanded, and the decider is not the requester.
The four-eyes rule is also a database CHECK, so even a bug here cannot persist a self-approval.

Deciding does not execute anything. After approval, the *same tool* is called again; the executor
finds the approved request by payload hash, re-evaluates policy, and consumes the approval in the
business transaction. There is deliberately no tool that approves: approval is reachable only
through an authenticated human endpoint.
"""

import uuid
from typing import Literal

from sqlalchemy.orm import Session

from app.audit.chain import AuditEvent, append_audit
from app.core.clock import Clock
from app.core.errors import (
    ApprovalExpiredError,
    ForbiddenError,
    ForbiddenRoleError,
    NotFoundError,
    SelfApprovalForbiddenError,
)
from app.core.security import Permission, Role, has_permission
from app.models import ApprovalRequest, User
from app.models.enums import ActorType, ApprovalActionType, ApprovalStatus, AuditOutcome
from app.services.governance.states import APPROVAL

APPROVER_PERMISSION: dict[ApprovalActionType, Permission] = {
    ApprovalActionType.QUOTE_DISCOUNT: Permission.QUOTE_DISCOUNT_APPROVE,
    ApprovalActionType.REFUND_PROCESS: Permission.REFUND_APPROVE,
    ApprovalActionType.CREDIT_NOTE_ISSUE: Permission.CREDIT_NOTE_APPROVE,
}

Decision = Literal["approve", "reject"]


def decide(session: Session, *, approval_id: uuid.UUID, decider: User, decision: Decision,
           note: str | None, clock: Clock) -> ApprovalRequest:
    """Record a decision in the caller's transaction (the caller commits)."""
    approval = session.get(ApprovalRequest, approval_id, with_for_update=True,
                           populate_existing=True)
    if approval is None:
        raise NotFoundError("approval request not found")
    if decider.role == Role.SYSTEM or not decider.is_active:
        raise ForbiddenError("only an active human can decide approvals")
    if decider.id == approval.requested_by_user_id:
        raise SelfApprovalForbiddenError("the requester cannot decide their own approval")
    if not has_permission(decider.role, APPROVER_PERMISSION[approval.action_type]):
        raise ForbiddenRoleError(
            f"role '{decider.role}' cannot decide {approval.action_type} approvals")
    now = clock.now()
    if approval.status == ApprovalStatus.PENDING and approval.expires_at <= now:
        # Not persisted here: the caller rolls back on error. Expiry sweeps are a separate job.
        raise ApprovalExpiredError("approval request has expired",
                                   extra={"approval_request_id": str(approval.id)})
    target = ApprovalStatus.APPROVED if decision == "approve" else ApprovalStatus.REJECTED
    APPROVAL.apply(approval, target)          # raises if no longer pending
    approval.decided_by_user_id = decider.id
    approval.decided_at = now
    approval.decision_note = note
    session.flush()
    _audit(session, approval, decider, f"approval.{target.value}", AuditOutcome.SUCCEEDED, clock)
    return approval


def _audit(session: Session, approval: ApprovalRequest, decider: User, action: str,
           outcome: AuditOutcome, clock: Clock) -> None:
    append_audit(session, AuditEvent(
        actor_type=ActorType.USER, actor_user_id=decider.id, run_id=approval.requested_by_run_id,
        action=action, entity_type="approval_request", entity_id=approval.id, outcome=outcome,
        changes={"status": approval.status, "action_type": approval.action_type,
                 "entity_type": approval.entity_type, "entity_id": approval.entity_id,
                 "amount": approval.amount},
        approval_required=True, approval_request_id=approval.id), clock=clock)
