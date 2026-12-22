"""Workflow runs (docs/architecture/04-api-contracts.md §2.2).

``POST /workflow-runs`` executes inline until the run is terminal or awaiting approval (ADR-0008).
``deterministic`` is Config A (rules), ``basic_llm`` Config B (a plain LLM tool loop on the reduced
executor; the ablation baseline) and ``flowops`` Config C (the LangGraph workflow).
"""

import threading
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import ClockDep, CurrentUser, UnitSessionDep
from app.api.ratelimit import RateLimiter, limit_reached
from app.api.routes.actions import ExecutorDep
from app.core.canonical import sha256_hex, to_jsonable
from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    IdempotencyKeyReusedError,
    NotFoundError,
)
from app.core.security import Permission, Role, has_permission
from app.llm import client_from_settings
from app.models import (
    ApprovalRequest,
    Escalation,
    ToolExecution,
    User,
    WorkflowRun,
    WorkflowStep,
)
from app.models.enums import RunChannel
from app.schemas.views import RunDetail, RunSummary
from app.workflows.config_a.driver import ConfigA
from app.workflows.config_b.driver import ConfigB
from app.workflows.config_c.checkpoint import make_checkpointer
from app.workflows.config_c.driver import ConfigC

router = APIRouter(tags=["workflow runs"])


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_text: Annotated[str, Field(min_length=1, max_length=4000)]
    system_config: Literal["deterministic", "basic_llm", "flowops"] = "deterministic"


def get_config_a(executor: ExecutorDep, clock: ClockDep) -> ConfigA:
    return ConfigA(executor, clock=clock)


ConfigADep = Annotated[ConfigA, Depends(get_config_a)]

_checkpointer_lock = threading.Lock()
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")


def _local_model(settings: Settings) -> bool:
    return settings.llm_provider == "openai_compatible" and any(
        host in settings.llm_base_url for host in LOCAL_HOSTS)


def get_config_c(request: Request, executor: ExecutorDep, clock: ClockDep) -> ConfigC:
    """Config C with the process-wide checkpointer (one small pool, opened on first use)."""
    state = request.app.state
    with _checkpointer_lock:
        if getattr(state, "checkpointer", None) is None:
            state.checkpointer, state.checkpoint_pool = make_checkpointer(
                state.settings, test=state.settings.env == "test")
    settings = state.settings
    return ConfigC(executor, clock=clock, llm=client_from_settings(settings),
                   checkpointer=state.checkpointer, local_model=_local_model(settings))


def get_config_b(request: Request, executor: ExecutorDep, clock: ClockDep) -> ConfigB:
    """Config B: same registry, gateway, clock and model as C, but the reduced executor."""
    settings = request.app.state.settings
    return ConfigB(executor.registry, clock=clock, llm=client_from_settings(settings),
                   gateway=executor.gateway, local_model=_local_model(settings),
                   executor_type=type(executor))


AI_SPENT = ("the public demo's model runs are used up for now; the rules engine (deterministic) "
            "still answers")


def _ai_budget(request: Request, user: User, config: str) -> JSONResponse | None:
    """The demo's AI spending cap: a guest's run that may call the model counts against an
    hourly budget per address and a daily one for everyone (``Settings.demo_ai_runs_*``)."""
    settings: Settings = request.app.state.settings
    if user.role != Role.GUEST or config == "deterministic" or settings.llm_provider == "none":
        return None                                           # no model: nothing to spend
    limiter: RateLimiter = request.app.state.rate_limiter     # always present in demo mode
    for name, key in (("ai_runs", limiter.ip_key(request, limiter.limits["ai_runs"])),
                      ("ai_runs_all", "ai_runs_all")):
        decision = limiter.check(key, limiter.limits[name])
        if not decision.allowed:
            return limit_reached(decision, AI_SPENT)
    return None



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


@router.post("/workflow-runs", response_model=RunSummary, status_code=201,
             responses={200: {"model": RunSummary, "description": "Idempotent replay"}})
def submit_run(body: RunRequest, request: Request, session: UnitSessionDep, user: CurrentUser,
               config_a: ConfigADep, executor: ExecutorDep, clock: ClockDep) -> JSONResponse:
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
    if (spent := _ai_budget(request, user, body.system_config)) is not None:
        return spent
    # B and C are built only when asked for, so Config A requests never open the checkpointer.
    driver: ConfigA | ConfigB | ConfigC = (
        get_config_c(request, executor, clock) if body.system_config == "flowops" else
        get_config_b(request, executor, clock) if body.system_config == "basic_llm" else config_a)
    run = driver.submit(session, actor=user, text=body.request_text, channel=RunChannel.API,
                        idempotency_key=key)
    return JSONResponse(run_view(session, run, detail=False), status_code=201)


@router.get("/workflow-runs/{run_id}", response_model=RunDetail)
def get_run(run_id: uuid.UUID, session: UnitSessionDep, user: CurrentUser) -> dict[str, Any]:
    run = session.get(WorkflowRun, run_id)
    if run is None:
        raise NotFoundError("run not found")
    if run.actor_user_id != user.id and not has_permission(user.role, Permission.AUDIT_READ) \
            and user.role != Role.ADMIN:
        raise ForbiddenError("only the requester or an auditor can view this run")
    return run_view(session, run, detail=True)
