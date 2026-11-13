"""What a tool handler receives: the session, who is acting, in which run, at what time, under
which policies. Handlers emit outbox events through the context so the executor can link them to
the tool execution that caused them."""

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.models import User
from app.policies.engine import PolicySet


@dataclass(frozen=True)
class PendingEvent:
    event_type: str
    aggregate_type: str
    aggregate_id: int
    payload: dict[str, Any]


@dataclass
class ToolContext:
    session: Session
    actor: User
    run_id: uuid.UUID
    clock: Clock
    policies: PolicySet
    step_id: int | None = None
    gateway: Any = None             # SimulatedGateway; Any avoids an import cycle
    approval_request_id: uuid.UUID | None = None   # set when an approval authorizes this call
    events: list[PendingEvent] = field(default_factory=list)

    def emit(self, event_type: str, aggregate_type: str, aggregate_id: int,
             payload: dict[str, Any]) -> None:
        """Queue an outbox event; it is inserted in the same transaction as the write."""
        self.events.append(PendingEvent(event_type, aggregate_type, aggregate_id, payload))
