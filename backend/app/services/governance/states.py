"""Approval and escalation state machines (docs/architecture/03-state-machines.md §3.8)."""

from app.models.enums import ApprovalStatus as A
from app.models.enums import EscalationStatus as E
from app.services.state_machine import StateMachine

APPROVAL = StateMachine("approval_request", A, initial=[A.PENDING], transitions={
    A.PENDING: [A.APPROVED, A.REJECTED, A.EXPIRED, A.CANCELLED],
    A.APPROVED: [A.EXECUTED, A.EXPIRED],
})

ESCALATION = StateMachine("escalation", E, initial=[E.OPEN], transitions={
    E.OPEN: [E.ACKNOWLEDGED, E.RESOLVED],
    E.ACKNOWLEDGED: [E.RESOLVED],
})
