"""Workflow-run lifecycle and step trace (docs/architecture/03-state-machines.md §1).

A run is persisted from its first moment, so a client that loses the connection can still fetch
it, and every node it passes through leaves a ``workflow_steps`` row with *observable facts*
(what was extracted, found, decided), never model reasoning. The recorder commits after each
step: a crash leaves a run whose trace shows exactly how far it got.
"""

import datetime as dt
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.canonical import sha256_hex, to_jsonable
from app.core.clock import Clock
from app.models import User, WorkflowRun, WorkflowStep
from app.models.enums import (
    RunChannel,
    RunStatus,
    StepStatus,
    SystemConfig,
    WorkflowType,
)
from app.observability.logging import redact
from app.services.execution.states import RUN

MAX_REQUEST_CHARS = 4000


@dataclass
class StepHandle:
    node: str
    output: dict[str, Any] = field(default_factory=dict)


class RunRecorder:
    def __init__(self, session: Session, run: WorkflowRun, clock: Clock) -> None:
        self.session = session
        self.run = run
        self.clock = clock

    @classmethod
    def create(cls, session: Session, *, actor: User, text: str, config: SystemConfig,
               channel: RunChannel, clock: Clock, idempotency_key: str | None = None,
               payload: dict[str, Any] | None = None) -> "RunRecorder":
        run = WorkflowRun(
            id=uuid.uuid4(), idempotency_key=idempotency_key,
            request_hash=sha256_hex({"text": text, "payload": payload or {}}),
            actor_user_id=actor.id, system_config=config, channel=channel,
            request_text=text[:MAX_REQUEST_CHARS], request_payload=to_jsonable(payload or {}),
            status=RunStatus.RECEIVED, started_at=clock.now())
        session.add(run)
        session.commit()
        structlog.contextvars.bind_contextvars(run_id=str(run.id))
        return cls(session, run, clock)

    @classmethod
    def load(cls, session: Session, run_id: uuid.UUID, clock: Clock) -> "RunRecorder":
        run = session.get_one(WorkflowRun, run_id, populate_existing=True)
        structlog.contextvars.bind_contextvars(run_id=str(run.id))
        return cls(session, run, clock)

    def move(self, status: RunStatus) -> None:
        RUN.apply(self.run, status)
        self.session.commit()

    @contextmanager
    def step(self, node: str, **inputs: Any) -> Iterator[StepHandle]:
        handle = StepHandle(node)
        started_wall, started = self.clock.now(), time.monotonic()
        status, error = StepStatus.SUCCEEDED, None
        self.run.current_node = node
        try:
            yield handle
        except BaseException as exc:      # BaseException too: an interrupted step is not a success
            status, error = StepStatus.FAILED, exc
            raise
        finally:
            self.session.rollback()          # never commit half-done work from inside a step
            run = self.session.get_one(WorkflowRun, self.run.id)
            run.current_node = node
            seq = (self.session.scalar(select(func.max(WorkflowStep.seq))
                                       .where(WorkflowStep.run_id == run.id)) or 0) + 1
            self.session.add(WorkflowStep(
                run_id=run.id, seq=seq, node=node, status=status,
                input_summary=to_jsonable(redact(inputs)) if inputs else None,
                output_summary=to_jsonable(redact(handle.output)) if handle.output else None,
                error_code=type(error).__name__ if error else None,
                error_detail=str(error)[:2000] if error else None,
                started_at=started_wall, finished_at=self.clock.now(),
                duration_ms=int((time.monotonic() - started) * 1000)))
            self.session.commit()
            self.run = run

    def finish(self, status: RunStatus, *, outcome: dict[str, Any],
               workflow_type: WorkflowType | None = None, intent: str | None = None,
               error_code: str | None = None, detail: str | None = None) -> WorkflowRun:
        run = self.session.get_one(WorkflowRun, self.run.id, populate_existing=True)
        if workflow_type is not None:
            run.workflow_type = workflow_type
        if intent is not None:
            run.intent = intent[:60]
        RUN.apply(run, status)
        run.outcome = to_jsonable(outcome)
        run.error_code = error_code
        run.error_detail = detail
        if status != RunStatus.AWAITING_APPROVAL:
            run.finished_at = max(self.clock.now(), run.started_at)
        self.session.commit()
        self.run = run
        return run


def elapsed(run: WorkflowRun, now: dt.datetime) -> float:
    return (now - run.started_at).total_seconds()
