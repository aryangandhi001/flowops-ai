"""Support state machines (docs/architecture/03-state-machines.md §3.4)."""

from app.models.enums import TicketStatus as T
from app.services.state_machine import StateMachine

TICKET = StateMachine("support_ticket", T, initial=[T.OPEN], transitions={
    T.OPEN: [T.IN_PROGRESS, T.ESCALATED],
    T.IN_PROGRESS: [T.PENDING_APPROVAL, T.RESOLVED, T.ESCALATED],
    T.PENDING_APPROVAL: [T.IN_PROGRESS, T.RESOLVED, T.ESCALATED],
    T.ESCALATED: [T.IN_PROGRESS],
    T.RESOLVED: [T.CLOSED],
})
