"""Direct actions: a UI/API form submission runs one tool as a single-step workflow run.

The run row (``system_config = 'direct'``) gives every direct action the same guarantees as an
AI-driven run: request-level idempotency, a trace, and the full ToolExecutor guard. Semantics of
``Idempotency-Key`` (docs/architecture/04-api-contracts.md §3):

* no run for (actor, key)            -> create the run and execute
* same key, same body, run finished  -> return the stored outcome (``Idempotent-Replayed: true``)
* same key, same body, still running -> 409 ``RUN_IN_PROGRESS``
* same key, different body           -> 422 ``IDEMPOTENCY_KEY_REUSED``
"""

import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.canonical import sha256_hex, to_jsonable
from app.core.clock import Clock
from app.core.errors import ConflictError, IdempotencyKeyReusedError
from app.models import User, WorkflowRun
from app.models.enums import RunChannel, RunStatus, SystemConfig, ToolExecutionStatus, WorkflowType
from app.policies.engine import load_active_policies
from app.services.execution.states import RUN
from app.tools.executor import ToolExecutor, ToolOutcome

S = ToolExecutionStatus
HTTP_FOR: dict[ToolExecutionStatus, int] = {
    S.SUCCEEDED: 201, S.APPROVAL_REQUIRED: 202, S.VALIDATION_FAILED: 400,
    S.UNAUTHORIZED: 403, S.REJECTED_UNKNOWN_TOOL: 404, S.POLICY_DENIED: 422,
    S.FAILED: 409, S.VERIFICATION_FAILED: 500,
}
RUN_STATUS_FOR: dict[ToolExecutionStatus, RunStatus] = {
    S.SUCCEEDED: RunStatus.COMPLETED, S.APPROVAL_REQUIRED: RunStatus.AWAITING_APPROVAL,
    S.POLICY_DENIED: RunStatus.REJECTED, S.UNAUTHORIZED: RunStatus.REJECTED,
    S.VALIDATION_FAILED: RunStatus.REJECTED, S.REJECTED_UNKNOWN_TOOL: RunStatus.REJECTED,
    S.FAILED: RunStatus.FAILED, S.VERIFICATION_FAILED: RunStatus.FAILED,
}
FAILED_CODE_HTTP = {"NOT_FOUND": 404, "VALIDATION_ERROR": 400, "DEPENDENCY_UNAVAILABLE": 503,
                    "FORBIDDEN": 403,
                    "INTERNAL_ERROR": 500}


def _body(run: WorkflowRun, outcome: dict[str, Any]) -> dict[str, Any]:
    return {"run_id": str(run.id), "run_status": run.status, **outcome}


def _outcome_dict(out: ToolOutcome) -> dict[str, Any]:
    body: dict[str, Any] = to_jsonable({
        "tool": out.tool_name, "status": out.status, "result": out.result,
        "error_code": out.error_code, "detail": out.detail,
        "approval_request_id": out.approval_request_id, "policy": out.policy,
        "tool_execution_id": out.tool_execution_id, "replayed": out.replayed,
        **({"errors": out.extra["errors"]} if "errors" in out.extra else {})})
    return body


# The business area of each direct action, so the Activity list can say Sales / Support / Finance
# for form actions as it does for free-text runs (escalation work belongs to no single area).
_AREA: dict[str, WorkflowType] = {
    **dict.fromkeys(("create_lead", "qualify_lead", "create_opportunity", "create_quote",
                     "issue_quote", "accept_quote", "create_product", "update_product",
                     "import_products", "create_company", "update_company", "create_contact",
                     "update_contact", "create_customer", "update_customer",
                     "import_companies", "record_enquiry", "decide_enquiry",
                     "erase_enquiry"), WorkflowType.SALES),
    **dict.fromkeys(("create_ticket", "classify_ticket", "resolve_ticket",
                     "create_replacement_order", "ship_order", "deliver_order"),
                    WorkflowType.SUPPORT),
    **dict.fromkeys(("request_refund", "process_refund", "settle_refund", "reject_refund",
                     "record_payment", "allocate_payment", "flag_payment", "generate_invoice",
                     "issue_credit_note", "reconcile_invoice", "record_refund_payout",
                     "correct_refund_payout_reference", "import_opening_invoices"),
                    WorkflowType.FINANCE),
}


@dataclass(frozen=True)
class DirectRun:
    run: WorkflowRun
    outcome: dict[str, Any]
    http_status: int
    replayed: bool = False


def execute_direct(*, session: Session, actor: User, clock: Clock, executor: ToolExecutor,
                   tool: str, args: dict[str, Any], summary: str, key: str | None,
                   keep_args: bool = True) -> DirectRun:
    """Run one tool as a single-step workflow run, with the idempotency semantics above.

    ``keep_args=False`` leaves the arguments out of the run row, for tools whose input is personal
    text kept in its own table (website enquiries)."""
    request_hash = sha256_hex({"tool": tool, "args": args})
    if key is not None:
        existing = session.scalar(select(WorkflowRun).where(
            WorkflowRun.actor_user_id == actor.id, WorkflowRun.idempotency_key == key))
        if existing is not None:
            if existing.request_hash != request_hash:
                raise IdempotencyKeyReusedError("this Idempotency-Key was used for another request")
            if existing.outcome is None:
                raise ConflictError("the original request is still running",
                                    extra={"run_id": str(existing.id)})
            return DirectRun(existing, existing.outcome, 200, replayed=True)

    run = WorkflowRun(id=uuid.uuid4(), idempotency_key=key, request_hash=request_hash,
                      actor_user_id=actor.id, system_config=SystemConfig.DIRECT,
                      workflow_type=_AREA.get(tool),
                      channel=RunChannel.API, request_text=summary[:4000],
                      request_payload=to_jsonable({"tool": tool, "args": args} if keep_args
                                                  else {"tool": tool}),
                      status=RunStatus.RECEIVED, started_at=clock.now())
    session.add(run)
    RUN.apply(run, RunStatus.RUNNING)
    run.current_node = "execute"
    try:
        session.commit()
    except IntegrityError as exc:           # the same key, sent twice at the same moment
        raise ConflictError("the original request is still running") from exc

    out = executor.execute(session, tool=tool, args=args, actor=actor, run_id=run.id,
                           policies=load_active_policies(session), plan_step="direct")
    outcome = _outcome_dict(out)
    run = session.get_one(WorkflowRun, run.id)
    RUN.apply(run, RUN_STATUS_FOR[out.status])
    if run.status != RunStatus.AWAITING_APPROVAL:
        run.finished_at = clock.now()
    run.outcome = outcome
    run.error_code = out.error_code
    run.error_detail = out.detail
    session.commit()

    status = HTTP_FOR[out.status]
    if out.status == S.FAILED and out.error_code in FAILED_CODE_HTTP:
        status = FAILED_CODE_HTTP[out.error_code]
    return DirectRun(run, outcome, status)


def run_direct_action(*, request: Request, session: Session, actor: User, clock: Clock,
                      executor: ToolExecutor, tool: str, args: dict[str, Any],
                      summary: str) -> JSONResponse:
    done = execute_direct(session=session, actor=actor, clock=clock, executor=executor, tool=tool,
                          args=args, summary=summary, key=request.headers.get("Idempotency-Key"))
    return JSONResponse(_body(done.run, done.outcome), status_code=done.http_status,
                        headers={"Idempotent-Replayed": "true"} if done.replayed else None)
