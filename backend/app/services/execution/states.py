"""Workflow-run and outbox-event state machines (03-state-machines.md §1, §3.9)."""

from app.models.enums import EventStatus as V
from app.models.enums import RunStatus as R
from app.services.state_machine import StateMachine

RUN = StateMachine("workflow_run", R, initial=[R.RECEIVED], transitions={
    R.RECEIVED: [R.RUNNING, R.REJECTED],
    R.RUNNING: [R.AWAITING_APPROVAL, R.COMPLETED, R.NEEDS_CLARIFICATION, R.ESCALATED,
                R.REJECTED, R.FAILED],
    R.AWAITING_APPROVAL: [R.RUNNING, R.CANCELLED],
})

DOMAIN_EVENT = StateMachine("domain_event", V, initial=[V.PENDING], transitions={
    V.PENDING: [V.PROCESSING],
    V.PROCESSING: [V.PROCESSED, V.FAILED],
    V.FAILED: [V.PROCESSING, V.DEAD],
})
