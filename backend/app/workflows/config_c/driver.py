"""Config C driver: submit a run to the graph, resume it after an approval decision.

The run row is created *before* the graph starts (so a client can always fetch it), and the
LangGraph ``thread_id`` is the run id, so the checkpoint of a paused run is found from the run
alone, by any process. ``resume`` may be called by a different process from the one that
paused the run: it needs only the database (the business tables and the checkpoint tables).

The resume value carries **no authority**. ``await_approval`` re-reads the approval row and the
executor re-checks everything; a forged ``{"approved": true}`` changes nothing (bypass #9).
"""

import logging
import uuid
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphRecursionError
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.errors import DependencyUnavailableError
from app.llm.base import LlmClient
from app.models import ApprovalRequest, User, WorkflowRun
from app.models.enums import ApprovalStatus, EscalationReason, RunChannel, RunStatus, SystemConfig
from app.policies.engine import load_active_policies
from app.tools.executor import ToolExecutor
from app.workflows.config_c.graph import RECURSION_LIMIT, Observer, build_graph
from app.workflows.config_c.nodes import Deps
from app.workflows.runs import RunRecorder

log = logging.getLogger(__name__)


class ConfigC:
    def __init__(self, executor: ToolExecutor, *, clock: Clock, llm: LlmClient | None,
                 checkpointer: BaseCheckpointSaver[Any], local_model: bool = False,
                 observe: Observer | None = None) -> None:
        self.executor, self.clock, self.llm = executor, clock, llm
        self.local_model = local_model
        self.graph = build_graph(checkpointer, observe=observe)

    def _deps(self, session: Session) -> Deps:
        return Deps(session, self.executor, self.clock, self.llm, self.local_model)

    @staticmethod
    def _config(run_id: uuid.UUID) -> RunnableConfig:
        return {"configurable": {"thread_id": str(run_id)}, "recursion_limit": RECURSION_LIMIT}

    def submit(self, session: Session, *, actor: User, text: str,
               channel: RunChannel = RunChannel.API, idempotency_key: str | None = None
               ) -> WorkflowRun:
        rec = RunRecorder.create(session, actor=actor, text=text, config=SystemConfig.FLOWOPS,
                                 channel=channel, clock=self.clock,
                                 idempotency_key=idempotency_key)
        initial = {"run_id": str(rec.run.id), "text": text, "llm_calls": 0, "replans": 0,
                   "removed": [], "executions": [], "errors": []}
        return self._invoke(session, rec.run.id, initial)

    def resume(self, session: Session, *, run_id: uuid.UUID,
               value: dict[str, Any] | None = None) -> WorkflowRun:
        run = session.get_one(WorkflowRun, run_id, populate_existing=True)
        if run.status != RunStatus.AWAITING_APPROVAL:
            return run
        approval = session.scalar(select(ApprovalRequest)
                                  .where(ApprovalRequest.requested_by_run_id == run.id)
                                  .order_by(ApprovalRequest.created_at.desc()).limit(1))
        if approval is not None and approval.status == ApprovalStatus.PENDING:
            return run                                   # nothing decided yet
        # Never an empty resume value: LangGraph 1.2 treats a falsy value (e.g. {}) as "no resume"
        # and leaves the graph interrupted. The value carries no authority either way.
        return self._invoke(session, run_id, Command(resume={"signal": "decided",
                                                             "forwarded": value or {}}))

    def recover(self, session: Session, *, run_id: uuid.UUID) -> WorkflowRun:
        """Continue a run whose process died mid-graph (01 §8.4): re-invoking with no input
        resumes from the last checkpoint and re-runs the interrupted node. Writes it had made
        are replayed by operation key, never repeated."""
        run = session.get_one(WorkflowRun, run_id, populate_existing=True)
        if run.status not in (RunStatus.RECEIVED, RunStatus.RUNNING):
            return run
        return self._invoke(session, run_id, None)

    def _invoke(self, session: Session, run_id: uuid.UUID, payload: Any) -> WorkflowRun:
        try:
            self.graph.invoke(payload, self._config(run_id),
                              context=self._deps(session), durability="sync")
        except GraphRecursionError:
            self._fail(session, run_id, "RETRY_EXHAUSTED", "graph step limit reached")
        except OperationalError as exc:
            # The database stayed unreachable through the execute node's retries (01 §8.4).
            # Writes already committed stay (e.g. a refund request); a human is told, and the
            # caller gets a typed 503, not a generic crash (04: DB down = DEPENDENCY_UNAVAILABLE).
            log.warning("config C run %s: database unavailable after retries", run_id)
            self._fail(session, run_id, "DEPENDENCY_UNAVAILABLE",
                       "database unavailable; retries exhausted", escalate=True)
            raise DependencyUnavailableError("database unavailable; the run was recorded as "
                                             "failed", extra={"run_id": str(run_id)}) from exc
        except Exception:
            log.exception("config C run %s crashed", run_id)
            self._fail(session, run_id, "INTERNAL_ERROR", "unexpected error; see logs")
            raise
        return session.get_one(WorkflowRun, run_id, populate_existing=True)

    def _fail(self, session: Session, run_id: uuid.UUID, code: str, detail: str, *,
              escalate: bool = False) -> None:
        session.rollback()
        rec = RunRecorder.load(session, run_id, self.clock)
        if rec.run.status == RunStatus.RUNNING:
            if escalate:      # through the executor like every other write, as the run's actor
                actor = session.get_one(User, rec.run.actor_user_id)
                self.executor.execute(
                    session, tool="escalate_case", actor=actor, run_id=run_id,
                    policies=load_active_policies(session),
                    plan_step=f"escalate.{EscalationReason.RETRY_EXHAUSTED}",
                    args={"entity_type": "workflow_run", "entity_id": str(run_id),
                          "reason_code": EscalationReason.RETRY_EXHAUSTED,
                          "assigned_role": "support_agent", "summary": f"{code}: {detail}"})
            rec.finish(RunStatus.FAILED, outcome={"decision": "escalate", "summary": detail},
                       error_code=code, detail=detail)
