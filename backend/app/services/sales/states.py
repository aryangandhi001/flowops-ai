"""Sales state machines (docs/architecture/03-state-machines.md §3.1-3.3)."""

from app.models.enums import LeadStatus as L
from app.models.enums import OpportunityStage as O
from app.models.enums import OrderStatus as R
from app.models.enums import QuoteStatus as Q
from app.services.state_machine import StateMachine

LEAD = StateMachine("lead", L, initial=[L.NEW], transitions={
    L.NEW: [L.QUALIFIED, L.DISQUALIFIED],
    L.QUALIFIED: [L.CONVERTED, L.DISQUALIFIED],
})

OPPORTUNITY = StateMachine("opportunity", O, initial=[O.PROSPECTING], transitions={
    O.PROSPECTING: [O.QUOTED, O.LOST],
    O.QUOTED: [O.WON, O.LOST],
})

# A discount above the hard cap is denied before a quote row exists; there is no state for it.
QUOTE = StateMachine("quote", Q, initial=[Q.DRAFT], transitions={
    Q.DRAFT: [Q.APPROVED, Q.PENDING_APPROVAL, Q.SUPERSEDED],
    Q.PENDING_APPROVAL: [Q.APPROVED, Q.REJECTED],
    Q.APPROVED: [Q.ACCEPTED, Q.EXPIRED, Q.SUPERSEDED],
})

ORDER = StateMachine("order", R, initial=[R.CREATED], transitions={
    R.CREATED: [R.SHIPPED, R.CANCELLED],
    R.SHIPPED: [R.DELIVERED],
})
