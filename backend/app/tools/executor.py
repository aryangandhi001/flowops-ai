"""ToolExecutor: the single write path (ADR-0006; docs/architecture/01-architecture.md §7).

Stages, in order. Each can stop the call with a typed status, and every stopped call is recorded
as a ``tool_executions`` row and an audit row too:

1. registered (and allowed in this context)     else ``rejected_unknown_tool``
2. arguments validate against the input model   else ``validation_failed``
3. actor holds the tool's permission            else ``unauthorized``
4. idempotent replay: a *succeeded* execution with the same operation key exists -> return its
   stored result without acting again
5. policy                                       ``policy_denied`` / approval needed
6. approval gate: an approved, unexpired, unused approval for this exact payload hash must
   exist                                  else ``approval_required`` (request created/reused)
7. handler + execution row + audit + outbox + approval marked ``executed``, inside a savepoint;
   postconditions are read back before commit  else ``verification_failed`` (rolled back)
8. commit                                       ``succeeded``

Replay (4) runs before policy and approval on purpose (a deviation from the first version of
Figure 1.4): an operation that already succeeded is done, and re-evaluating its approval would
wrongly block it because the approval is now ``executed``.

Transaction ownership: the executor commits or rolls back the session it is given, once per
call. The caller must not hold it inside ``session.begin()``.
"""

import datetime as dt
import random
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import structlog
from pydantic import BaseModel, ValidationError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.audit.chain import AuditEvent, append_audit
from app.core.canonical import sha256_hex, to_jsonable
from app.core.clock import Clock
from app.core.errors import ConflictError, FlowOpsError
from app.core.security import ROLE_PERMISSIONS, Permission, Role, has_permission
from app.models import ApprovalRequest, DomainEvent, ToolExecution, User
from app.models.enums import (
    ActorType,
    ApprovalStatus,
    AuditOutcome,
    ToolExecutionStatus,
)
from app.observability.logging import REDACTED, get_logger, redact
from app.policies.engine import PolicyDecision, PolicySet
from app.tools.context import ToolContext
from app.tools.registry import ToolRegistry, ToolSpec

log = get_logger(__name__)

S = ToolExecutionStatus
RETRYABLE_SQLSTATES = {"40001", "40P01"}       # serialization failure, deadlock
MAX_TRANSIENT_RETRIES = 3


@dataclass(frozen=True)
class ToolOutcome:
    status: ToolExecutionStatus
    tool_name: str
    tool_execution_id: int | None = None
    result: dict[str, Any] | None = None
    error_code: str | None = None
    detail: str | None = None
    approval_request_id: uuid.UUID | None = None
    policy: dict[str, Any] | None = None
    replayed: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def succeeded(self) -> bool:
        return self.status == S.SUCCEEDED


def approver_role(permission: Permission) -> Role:
    """The human role an approval is routed to: the first role holding the approver permission."""
    for role in Role:
        if role not in (Role.ADMIN, Role.SYSTEM) and permission in ROLE_PERMISSIONS[role]:
            return role
    raise ValueError(f"no human role holds {permission}")


def _safe_json(value: Any) -> Any:
    try:
        return to_jsonable(redact(value))
    except (TypeError, ValueError):
        return {"_unrepresentable": type(value).__name__}


def _stored_args(value: Any, private: frozenset[str]) -> Any:
    """What ``tool_executions`` keeps of the arguments (see ``ToolSpec.private_fields``)."""
    if private and isinstance(value, dict):
        value = {k: REDACTED if k in private and v is not None else v for k, v in value.items()}
    return _safe_json(value)


def _exact_json(value: Any) -> Any:
    try:
        return to_jsonable(value)
    except (TypeError, ValueError):
        return {"_unrepresentable": repr(value)[:500]}


def _actor_type(actor: User) -> ActorType:
    return ActorType.SYSTEM if actor.role == Role.SYSTEM else ActorType.USER


class ToolExecutor:
    def __init__(self, registry: ToolRegistry, *, clock: Clock, gateway: Any = None,
                 reduced: bool = False) -> None:
        """``reduced=True`` is Config B's executor (``01`` §4): argument validation, RBAC, the
        domain handler's own checks, database constraints and audit, but **no** policy engine,
        approval gate, idempotent replay or postcondition verification. It exists only so the
        benchmark can measure what the control layer adds; nothing else may construct it."""
        self.registry = registry
        self.clock = clock
        self.gateway = gateway
        self.reduced = reduced

    # --- public entry point --------------------------------------------------------------------

    def execute(self, session: Session, *, tool: str, args: Any, actor: User,
                run_id: uuid.UUID, policies: PolicySet, plan_step: str = "1",
                step_id: int | None = None,
                allowed_tools: frozenset[str] | None = None) -> ToolOutcome:
        with structlog.contextvars.bound_contextvars(run_id=str(run_id), tool=tool):
            return self._execute(session, tool=tool, args=args, actor=actor, run_id=run_id,
                                 policies=policies, plan_step=plan_step, step_id=step_id,
                                 allowed_tools=allowed_tools)

    def _execute(self, session: Session, *, tool: str, args: Any, actor: User,
                 run_id: uuid.UUID, policies: PolicySet, plan_step: str,
                 step_id: int | None, allowed_tools: frozenset[str] | None) -> ToolOutcome:
        args = self._incoming(session, tool=tool, args=args, actor=actor)
        # Hashes use the exact arguments; storage uses the redacted ones. Hashing redacted values
        # would make two requests differing only in an email address look identical.
        raw_exact = _exact_json(args)
        spec = self.registry.get(tool)
        private = spec.private_fields if spec is not None else frozenset()
        base = dict(session=session, tool=tool, actor=actor, run_id=run_id, step_id=step_id,
                    op_key=sha256_hex({"run": run_id, "step": plan_step, "tool": tool,
                                       "args": raw_exact}),
                    args_json=_stored_args(args, private), args_exact=raw_exact)

        if spec is None or (allowed_tools is not None and tool not in allowed_tools):
            return self._blocked(**base, status=S.REJECTED_UNKNOWN_TOOL,
                                 code="UNKNOWN_OR_DISALLOWED_TOOL",
                                 detail=f"tool {tool!r} is not available here")

        try:
            parsed = spec.input_model.model_validate(args)
        except ValidationError as exc:
            errors = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors()]
            return self._blocked(**base, status=S.VALIDATION_FAILED, code="VALIDATION_ERROR",
                                 detail="arguments do not match the tool's schema",
                                 extra={"errors": errors})

        dumped = parsed.model_dump(mode="python")
        args_json = to_jsonable(dumped)          # exact; used for hashes and approval payloads
        base.update(args_json=_stored_args(dumped, private), args_exact=args_json,
                    op_key=sha256_hex({"run": run_id, "step": plan_step, "tool": tool,
                                       "args": args_json}))

        if not has_permission(actor.role, spec.permission):
            return self._blocked(**base, status=S.UNAUTHORIZED, code="FORBIDDEN",
                                 detail=f"role '{actor.role}' lacks '{spec.permission}'")

        refusal = self._refusal(session, spec, parsed, actor)
        if refusal is not None:
            return self._blocked(**base, status=S.UNAUTHORIZED, code="FORBIDDEN", detail=refusal)

        ctx = ToolContext(session=session, actor=actor, run_id=run_id, clock=self.clock,
                          policies=policies, step_id=step_id, gateway=self.gateway)
        if self.reduced:
            return self._run(ctx, spec, parsed, None, None, base, verify=False)

        replay = session.scalar(select(ToolExecution).where(
            ToolExecution.idempotency_key == base["op_key"],
            ToolExecution.status == S.SUCCEEDED))
        if replay is not None:
            session.rollback()          # nothing written; release the read snapshot
            return ToolOutcome(S.SUCCEEDED, tool, replay.id, replay.result, replayed=True)
        try:
            decision = spec.policy(ctx, parsed) if spec.policy else None
        except FlowOpsError as exc:
            session.rollback()
            return self._blocked(**base, status=S.FAILED, code=exc.code, detail=exc.detail)
        if decision is not None and not decision.allowed:
            return self._blocked(**base, status=S.POLICY_DENIED, code="POLICY_DENIED",
                                 detail="; ".join(decision.violations), decision=decision)

        approval: ApprovalRequest | None = None
        if decision is not None and decision.requires_approval:
            if spec.approval_action is None or spec.approval_target is None:
                raise RuntimeError(f"{tool}: policy requires approval but the tool is not gated")
            approval = self._usable_approval(ctx, spec, parsed, args_json)
            if approval is None:
                return self._request_approval(ctx, spec, parsed, args_json, decision, base)

        return self._run(ctx, spec, parsed, decision, approval, base)

    # --- for a narrower executor (app/demo/sandbox.py); here they change nothing -----------------

    def _incoming(self, session: Session, *, tool: str, args: Any, actor: User) -> Any:
        """The arguments to use instead of ``args``, before anything is hashed or stored."""
        return args

    def _refusal(self, session: Session, spec: ToolSpec, parsed: BaseModel,
                 actor: User) -> str | None:
        """Why this actor may not make this call although the role holds the permission."""
        return None

    # --- stage 6: approvals ----------------------------------------------------------------------

    def _payload(self, ctx: ToolContext, spec: ToolSpec, parsed: BaseModel,
                 args_json: Any) -> tuple[dict[str, Any], str, Any]:
        assert spec.approval_action is not None and spec.approval_target is not None
        target = spec.approval_target(ctx, parsed)
        # The amount is part of the hash: approving ₹12,000 can never authorize ₹50,000.
        payload = {"action_type": spec.approval_action.value, "entity_type": target.entity_type,
                   "entity_id": target.entity_id, "amount": target.amount, "args": args_json}
        return payload, sha256_hex(payload), target

    def _usable_approval(self, ctx: ToolContext, spec: ToolSpec, parsed: BaseModel,
                         args_json: Any) -> ApprovalRequest | None:
        _, payload_hash, target = self._payload(ctx, spec, parsed, args_json)
        return ctx.session.scalar(select(ApprovalRequest).where(
            ApprovalRequest.action_type == spec.approval_action,
            ApprovalRequest.entity_type == target.entity_type,
            ApprovalRequest.entity_id == target.entity_id,
            ApprovalRequest.payload_hash == payload_hash,
            ApprovalRequest.status == ApprovalStatus.APPROVED,
            ApprovalRequest.expires_at > self.clock.now()))

    def _request_approval(self, ctx: ToolContext, spec: ToolSpec, parsed: BaseModel,
                          args_json: Any, decision: PolicyDecision,
                          base: dict[str, Any]) -> ToolOutcome:
        session = ctx.session
        payload, payload_hash, target = self._payload(ctx, spec, parsed, args_json)
        existing = session.scalar(select(ApprovalRequest).where(
            ApprovalRequest.action_type == spec.approval_action,
            ApprovalRequest.entity_type == target.entity_type,
            ApprovalRequest.entity_id == target.entity_id,
            ApprovalRequest.payload_hash == payload_hash,
            ApprovalRequest.status == ApprovalStatus.PENDING))
        if existing is None:
            assert decision.approver_permission is not None
            hours = ctx.policies.get("approvals.expiry_hours")
            existing = ApprovalRequest(
                id=uuid.uuid4(), action_type=spec.approval_action,
                entity_type=target.entity_type, entity_id=target.entity_id,
                payload=to_jsonable(payload), payload_hash=payload_hash, amount=target.amount,
                reason="; ".join(decision.violations),
                policy_refs=[r.as_dict() for r in decision.policy_refs],
                required_role=approver_role(decision.approver_permission),
                requested_by_user_id=ctx.actor.id, requested_by_run_id=ctx.run_id,
                expires_at=self.clock.now() + dt.timedelta(hours=hours))
            session.add(existing)
            session.flush()
            if spec.on_approval_requested is not None:
                spec.on_approval_requested(ctx, parsed)
        return self._blocked(**base, status=S.APPROVAL_REQUIRED, code="APPROVAL_REQUIRED",
                             detail=existing.reason, decision=decision, approval=existing)

    # --- stages 7-8: the transaction -----------------------------------------------------------

    def _run(self, ctx: ToolContext, spec: ToolSpec, parsed: BaseModel,
             decision: PolicyDecision | None, approval: ApprovalRequest | None,
             base: dict[str, Any], *, verify: bool = True) -> ToolOutcome:
        session = ctx.session
        started = time.monotonic()
        for attempt in range(1, MAX_TRANSIENT_RETRIES + 2):
            ctx.events.clear()
            ctx.approval_request_id = approval.id if approval is not None else None
            savepoint = session.begin_nested()
            try:
                result = spec.handler(ctx, parsed)
                session.flush()
                if approval is not None:
                    self._consume_approval(session, approval)
                violations = (spec.postconditions(ctx, parsed, result)
                              if spec.postconditions and verify else [])
                if violations:
                    savepoint.rollback()
                    return self._blocked(**base, status=S.VERIFICATION_FAILED,
                                         code="VERIFICATION_FAILED", detail="; ".join(violations),
                                         decision=decision)
                execution = self._record(session, base, S.SUCCEEDED, decision=decision,
                                         approval=approval, result=result.data,
                                         duration_ms=int((time.monotonic() - started) * 1000),
                                         attempt=attempt)
                for event in ctx.events:
                    session.add(DomainEvent(
                        event_type=event.event_type, aggregate_type=event.aggregate_type,
                        aggregate_id=event.aggregate_id, payload=to_jsonable(event.payload),
                        causation_tool_execution_id=execution.id,
                        available_at=self.clock.now()))
                self._audit(session, base, AuditOutcome.SUCCEEDED, execution=execution,
                            entity_type=result.entity_type, entity_id=result.entity_id,
                            changes=result.data, decision=decision, approval=approval)
                savepoint.commit()
                session.commit()
                return ToolOutcome(S.SUCCEEDED, spec.name, execution.id, execution.result,
                                   approval_request_id=approval.id if approval else None,
                                   policy=decision.as_dict() if decision else None)
            except OperationalError as exc:
                savepoint.rollback()
                sqlstate = getattr(exc.orig, "sqlstate", None)
                if sqlstate in RETRYABLE_SQLSTATES and attempt <= MAX_TRANSIENT_RETRIES:
                    # full jitter; B311: nobody gains by predicting a retry delay
                    time.sleep(random.uniform(0, 0.05 * 2 ** attempt))  # nosec B311
                    continue
                return self._failed(base, exc, "DEPENDENCY_UNAVAILABLE", decision)
            except FlowOpsError as exc:
                savepoint.rollback()
                # Only a structured ``errors`` list (e.g. per-row import problems) is passed on;
                # other extras (duplicate candidates, ids) stay out of outcomes, unchanged.
                errors = exc.extra.get("errors")
                return self._failed(base, exc, exc.code, decision, detail=exc.detail,
                                    extra={"errors": errors} if errors is not None else None)
            except StaleDataError as exc:
                savepoint.rollback()
                return self._failed(base, exc, "VERSION_CONFLICT", decision,
                                    detail="the record was modified concurrently")
            except IntegrityError as exc:
                savepoint.rollback()
                constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
                return self._failed(base, exc, "CONSTRAINT_VIOLATION", decision,
                                    detail=f"rejected by {constraint}",
                                    extra={"constraint": constraint})
            except Exception as exc:
                savepoint.rollback()
                log.error("tool_handler_crashed", tool=spec.name, exc_info=exc)
                return self._failed(base, exc, "INTERNAL_ERROR", decision,
                                    detail="the tool failed unexpectedly")
        raise AssertionError("unreachable")

    def _consume_approval(self, session: Session, approval: ApprovalRequest) -> None:
        """Single use: only one transaction can move this approval from approved to executed."""
        moved = session.execute(
            update(ApprovalRequest)
            .where(ApprovalRequest.id == approval.id,
                   ApprovalRequest.status == ApprovalStatus.APPROVED,
                   ApprovalRequest.version == approval.version)
            .values(status=ApprovalStatus.EXECUTED, executed_at=self.clock.now(),
                    version=ApprovalRequest.version + 1)
            .execution_options(synchronize_session=False)
            .returning(ApprovalRequest.id)).scalar()
        if moved is None:
            raise ConflictError("approval was already used or is no longer approved")
        session.expire(approval)

    # --- recording -----------------------------------------------------------------------------

    def _record(self, session: Session, base: dict[str, Any], status: ToolExecutionStatus, *,
                decision: PolicyDecision | None = None,
                approval: ApprovalRequest | None = None, result: dict[str, Any] | None = None,
                code: str | None = None, detail: str | None = None, duration_ms: int | None = None,
                attempt: int = 1) -> ToolExecution:
        spec = self.registry.get(base["tool"])
        now = self.clock.now()
        execution = ToolExecution(
            run_id=base["run_id"], step_id=base["step_id"], tool_name=base["tool"][:60],
            tool_version=spec.version if spec else 1, actor_user_id=base["actor"].id,
            idempotency_key=base["op_key"], args_redacted=base["args_json"],
            args_hash=sha256_hex(base["args_exact"]), status=status,
            policy_decision=decision.as_dict() if decision else None,
            approval_request_id=approval.id if approval else None,
            result=to_jsonable(result) if result is not None else None,
            error_code=code, error_detail=detail, attempt=attempt, started_at=now,
            finished_at=now, duration_ms=duration_ms)
        session.add(execution)
        session.flush()
        return execution

    def _audit(self, session: Session, base: dict[str, Any], outcome: AuditOutcome, *,
               execution: ToolExecution, entity_type: str, entity_id: Any,
               changes: dict[str, Any], decision: PolicyDecision | None,
               approval: ApprovalRequest | None) -> None:
        append_audit(session, AuditEvent(
            actor_type=_actor_type(base["actor"]), actor_user_id=base["actor"].id,
            run_id=base["run_id"], tool_execution_id=execution.id,
            action=f"tool.{base['tool'][:60]}", entity_type=entity_type, entity_id=entity_id,
            outcome=outcome, changes=changes,
            policy_passed=None if decision is None else decision.allowed,
            policy_refs=None if decision is None else [r.as_dict() for r in decision.policy_refs],
            approval_required=None if decision is None else decision.requires_approval,
            approval_request_id=approval.id if approval else None), clock=self.clock)

    def _blocked(self, *, session: Session, tool: str, actor: User, run_id: uuid.UUID,
                 step_id: int | None, op_key: str, args_json: Any, args_exact: Any,
                 status: ToolExecutionStatus,
                 code: str, detail: str, decision: PolicyDecision | None = None,
                 approval: ApprovalRequest | None = None,
                 extra: dict[str, Any] | None = None) -> ToolOutcome:
        """Record a stopped call (execution row + ``blocked``/``failed`` audit row) and commit."""
        if status != S.FAILED:            # failures are logged by _failed, with the exception type
            log.info("tool_blocked", status=status.value, code=code)
        base = dict(tool=tool, actor=actor, run_id=run_id, step_id=step_id, op_key=op_key,
                    args_json=args_json, args_exact=args_exact)
        execution = self._record(session, base, status, decision=decision, approval=approval,
                                 code=code, detail=detail)
        spec = self.registry.get(tool)
        outcome = AuditOutcome.FAILED if status in (S.FAILED, S.VERIFICATION_FAILED) \
            else AuditOutcome.BLOCKED
        self._audit(session, base, outcome, execution=execution,
                    entity_type=spec.entity_type if spec else "tool",
                    entity_id=None, changes={"status": status.value, "error_code": code,
                                             "detail": detail},
                    decision=decision, approval=approval)
        session.commit()
        return ToolOutcome(status, tool, execution.id, None, code, detail,
                           approval.id if approval else None,
                           decision.as_dict() if decision else None, extra=extra or {})

    def _failed(self, base: dict[str, Any], exc: BaseException, code: str,
                decision: PolicyDecision | None, *, detail: str | None = None,
                extra: dict[str, Any] | None = None) -> ToolOutcome:
        log.info("tool_failed", tool=base["tool"], code=code, error=type(exc).__name__)
        return self._blocked(**base, status=S.FAILED, code=code,
                             detail=detail or type(exc).__name__, decision=decision, extra=extra)
