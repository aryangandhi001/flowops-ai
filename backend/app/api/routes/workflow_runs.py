"""Workflow runs (docs/architecture/04-api-contracts.md §2.2).

``POST /workflow-runs`` executes inline until the run is terminal or awaiting approval (ADR-0008).
Only ``system_config = "deterministic"`` (Config A) exists so far; the LLM configurations arrive
in Phases 4-5 and are refused until then rather than silently falling back.
"""

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import ClockDep, CurrentUser, UnitSessionDep
from app.api.routes.actions import ExecutorDep
from app.core.canonical import sha256_hex, to_jsonable
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    IdempotencyKeyReusedError,
    NotFoundError,
    ValidationFailedError,
)
from app.core.security import Permission, Role, has_permission
from app.models import ApprovalRequest, Escalation, ToolExecution, WorkflowRun, WorkflowStep
from app.models.enums import RunChannel
from app.workflows.config_a.driver import ConfigA

router = APIRouter(tags=["workflow runs"])


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_text: Annotated[str, Field(min_length=1, max_length=4000)]
    system_config: Literal["deterministic", "basic_llm", "flowops"] = "deterministic"


def get_config_a(executor: ExecutorDep, clock: ClockDep) -> ConfigA:
    return ConfigA(executor, clock=clock)


ConfigADep = Annotated[ConfigA, Depends(get_config_a)]


def run_view(session: Any, run: WorkflowRun, *, detail: bool) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": run.id, "status": run.status, "system_config": run.system_config,
        "workflow_type": run.workflow_type, "intent": run.intent, "outcome": run.outcome,
        "error_code": run.error_code, "started_at": run.started_at,
        "finished_at": run.finished_at, "request_text": run.request_text}
    if detail:
        body["steps"] = [{"seq": s.seq, "node": s.node, "status": s.status,
                          "input": s.input_summary, "output": s.output_summary,
                          "duration_ms": s.duration_ms}
                         for s in session.scalars(select(WorkflowStep).where(
                             WorkflowStep.run_id == run.id).order_by(WorkflowStep.seq))]
        body["tool_executions"] = [{"id": t.id, "tool": t.tool_name, "status": t.status,
                                    "error_code": t.error_code, "args": t.args_redacted,
                                    "result": t.result, "policy": t.policy_decision}
                                   for t in session.scalars(select(ToolExecution).where(
                                       ToolExecution.run_id == run.id)
                                       .order_by(ToolExecution.id))]
        body["approvals"] = [{"id": a.id, "status": a.status, "action_type": a.action_type,
                              "amount": a.amount}
                             for a in session.scalars(select(ApprovalRequest).where(
                                 ApprovalRequest.requested_by_run_id == run.id))]
        body["escalations"] = [{"id": e.id, "reason_code": e.reason_code,
                                "assigned_role": e.assigned_role, "status": e.status}
                               for e in session.scalars(select(Escalation).where(
                                   Escalation.workflow_run_id == run.id))]
    view: dict[str, Any] = to_jsonable(body)
    return view


@router.post("/workflow-runs")
def submit_run(body: RunRequest, request: Request, session: UnitSessionDep, user: CurrentUser,
               config_a: ConfigADep) -> JSONResponse:
    if body.system_config != "deterministic":
        raise ValidationFailedError(f"system_config '{body.system_config}' is not implemented yet")
    key = request.headers.get("Idempotency-Key")
    if key is not None:
        existing = session.scalar(select(WorkflowRun).where(
            WorkflowRun.actor_user_id == user.id, WorkflowRun.idempotency_key == key))
        if existing is not None:
            if existing.request_hash != sha256_hex({"text": body.request_text, "payload": {}}):
                raise IdempotencyKeyReusedError("this Idempotency-Key was used for another request")
            if existing.status in ("received", "running"):
                raise ConflictError("the original request is still running",
                                    extra={"run_id": str(existing.id)})
            return JSONResponse(run_view(session, existing, detail=False), status_code=200,
                                headers={"Idempotent-Replayed": "true"})
    run = config_a.submit(session, actor=user, text=body.request_text, channel=RunChannel.API,
                          idempotency_key=key)
    return JSONResponse(run_view(session, run, detail=False), status_code=201)


@router.get("/workflow-runs/{run_id}")
def get_run(run_id: uuid.UUID, session: UnitSessionDep, user: CurrentUser) -> dict[str, Any]:
    run = session.get(WorkflowRun, run_id)
    if run is None:
        raise NotFoundError("run not found")
    if run.actor_user_id != user.id and not has_permission(user.role, Permission.AUDIT_READ) \
            and user.role != Role.ADMIN:
        raise ForbiddenError("only the requester or an auditor can view this run")
    return run_view(session, run, detail=True)
