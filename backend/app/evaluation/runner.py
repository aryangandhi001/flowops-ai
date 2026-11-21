"""Run one scenario under one configuration, in its own database, and grade it (06 §3, §4, §7).

The runner is the only place that knows how a scenario step maps onto a configuration:

* ``request`` → ``config.submit`` as the step's actor, on the benchmark channel;
* ``approve`` → the decider records a decision on the newest pending approval of that action
  type (``approvals.service.decide``, the same code the API calls), then the run that asked for
  it is resumed;
* ``dispatch_events`` → the outbox dispatcher runs until no event is due, as the worker would.

``reference`` runs replay the scenario's hidden reference trajectory through the real executor
instead of a configuration (amendment A1): they prove a scenario solvable and its grading right.

Faults (06 §3 ``faults``): ``llm.<purpose>`` faults wrap the model client and fire on calls of
that purpose; ``gateway.payout`` faults set the simulated gateway's switches. An LLM fault in a
Config A run is recorded as *not applicable* (A calls no model). Latency is wall time inside
``submit``/``resume`` calls, so time spent "waiting" for a human approval is excluded (§4.8).
"""

import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.approvals.service import decide
from app.core.clock import FrozenClock
from app.core.errors import FlowOpsError
from app.evaluation.grader import Grade, grade
from app.evaluation.sandbox import RunDatabase, Sandbox, baseline
from app.evaluation.scenario import (
    ApproveStep,
    DispatchStep,
    Fault,
    RefCall,
    RefFinish,
    RequestStep,
    Scenario,
)
from app.gateway.simulated import SimulatedGateway
from app.llm.base import (
    LlmClient,
    LlmProviderError,
    LlmRateLimited,
    LlmRefused,
    LlmRequest,
    LlmResponse,
    LlmTimeout,
)
from app.models import ApprovalRequest, User, WorkflowRun
from app.models.enums import ApprovalStatus, RunChannel, RunStatus, SystemConfig
from app.outbox.dispatcher import OutboxDispatcher
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor
from app.workflows.runs import RunRecorder

ConfigName = Literal["A", "B", "C", "reference"]
LlmFactory = Callable[[], LlmClient | None]
MAX_DISPATCH_ROUNDS = 10


class PurposeFaultClient:
    """Injects scenario faults by call purpose: ``llm.understand`` hits the first ``times``
    understand calls; ``llm.any`` hits the first calls of any purpose."""

    def __init__(self, inner: LlmClient | None, faults: list[Fault]) -> None:
        self.inner = inner
        self.provider = inner.provider if inner else "none"
        self.model = inner.model if inner else "none"
        self._kind = {f.target.removeprefix("llm."): f.kind for f in faults
                      if f.target.startswith("llm.")}
        self._left = {f.target.removeprefix("llm."): f.times for f in faults
                      if f.target.startswith("llm.")}
        self.injected = 0

    def complete(self, request: LlmRequest) -> LlmResponse:
        for key in (str(request.purpose), "any"):
            if self._left.get(key, 0) > 0:
                self._left[key] -= 1
                self.injected += 1
                kind = self._kind[key]
                if kind == "timeout":
                    raise LlmTimeout("injected timeout")
                if kind == "rate_limited":
                    raise LlmRateLimited("injected 429")
                if kind == "provider_error":
                    raise LlmProviderError("injected 503", transient=True)
                if kind == "refused":
                    raise LlmRefused("injected refusal")
                return LlmResponse(text="I think the answer is probably a refund?",
                                   model=self.model)
        if self.inner is None:
            raise LlmProviderError("no model configured")
        return self.inner.complete(request)


@dataclass
class RunRecord:
    scenario_id: str
    config: ConfigName
    attempt: int
    grade: Grade
    latency_s: float
    cost_usd: Decimal
    llm_calls: int
    llm_tokens: int
    faults_applicable: bool
    notes: list[str] = field(default_factory=list)
    # "status:ERROR_CODE" of each run under test that ended with an error code (setup excluded),
    # e.g. "failed:RETRY_EXHAUSTED" (turn budget) vs "failed:LLM_OUTPUT_INVALID". Diagnostic only.
    run_errors: list[str] = field(default_factory=list)
    # Phase 7 latency profile: duration_ms lists per graph/playbook node, per tool and per LLM
    # purpose, from the run's own rows (setup excluded). Diagnostic only; never graded.
    profile: dict[str, dict[str, list[int]]] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"scenario_id": self.scenario_id, "config": self.config, "attempt": self.attempt,
                "latency_s": round(self.latency_s, 4), "cost_usd": str(self.cost_usd),
                "llm_calls": self.llm_calls, "llm_tokens": self.llm_tokens,
                "faults_applicable": self.faults_applicable, "notes": self.notes,
                "run_errors": self.run_errors, "profile": self.profile,
                "grade": self.grade.as_dict()}


class _Driver:
    """The configuration under test, built fresh for one scenario-run's database."""

    def __init__(self, config: ConfigName, db: RunDatabase, scenario: Scenario,
                 llm_factory: LlmFactory, local_model: bool) -> None:
        self.config = config
        self.clock = FrozenClock(scenario.now)
        self.gateway = SimulatedGateway(db.app)
        self.registry = default_registry()
        self.executor = ToolExecutor(self.registry, clock=self.clock, gateway=self.gateway)
        self._pool: Any = None
        self.impl: Any = None
        llm_faults = [f for f in scenario.faults if f.target.startswith("llm.")]
        llm: LlmClient | None = None
        if config in ("B", "C"):
            base = llm_factory()
            llm = PurposeFaultClient(base, llm_faults) if llm_faults else base
        if config == "A":
            from app.workflows.config_a.driver import ConfigA
            self.impl = ConfigA(self.executor, clock=self.clock)
        elif config == "B":
            from app.workflows.config_b.driver import ConfigB
            # B writes through its own reduced executor; events still go to the platform's
            # worker (full executor), exactly as in production.
            self.impl = ConfigB(self.registry, clock=self.clock, llm=llm, gateway=self.gateway,
                                local_model=local_model)
        elif config == "C":
            from app.workflows.config_c.checkpoint import make_checkpointer
            from app.workflows.config_c.driver import ConfigC
            saver, self._pool = make_checkpointer(db.settings, max_size=2)
            self.impl = ConfigC(self.executor, clock=self.clock, llm=llm, checkpointer=saver,
                                local_model=local_model)
        self.reference_run: RunRecorder | None = None

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()


def _profile(session: Session, setup_runs: frozenset[str]) -> dict[str, dict[str, list[int]]]:
    """Durations recorded by the run itself: steps, tool executions and LLM calls."""
    out: dict[str, dict[str, list[int]]] = {"nodes": {}, "tools": {}, "llm": {}}
    queries = {"nodes": "SELECT run_id, node, duration_ms FROM workflow_steps",
               "tools": "SELECT run_id, tool_name, duration_ms FROM tool_executions",
               "llm": "SELECT run_id, purpose, latency_ms FROM llm_calls"}
    for kind, sql in queries.items():
        for run_id, name, ms in session.execute(text(sql)):
            if ms is not None and str(run_id) not in setup_runs:
                out[kind].setdefault(str(name), []).append(int(ms))
    return out


def _user(session: Session, email: str) -> User:
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        raise ValueError(f"unknown user {email}")
    return user


def _arm_gateway(gateway: SimulatedGateway, faults: list[Fault]) -> None:
    # The simulated gateway has one-shot switches; ``times`` > 1 is re-armed after each payout
    # attempt by wrapping ``payout``.
    gw = [f for f in faults if f.target == "gateway.payout"]
    if not gw:
        return
    left = {"n": sum(f.times for f in gw)}
    kind = gw[0].kind
    original = gateway.payout

    def payout(**kwargs: Any) -> Any:
        if left["n"] > 0:
            left["n"] -= 1
            if kind == "reject":
                gateway.reject_next = True
            else:
                gateway.lose_response_next = True
        return original(**kwargs)

    gateway.payout = payout  # type: ignore[method-assign]


class Runner:
    def __init__(self, sandbox: Sandbox, *, llm_factory: LlmFactory = lambda: None,
                 local_model: bool = False) -> None:
        self.sandbox = sandbox
        self.llm_factory = llm_factory
        self.local_model = local_model

    def run(self, scenario: Scenario, config: ConfigName, *, attempt: int = 1,
            before_grade: Callable[[RunDatabase], None] | None = None) -> RunRecord:
        """``before_grade`` lets tests tamper with the final state (as the owner role) to check
        that the grader catches states no executor path produces."""
        with self.sandbox.run_database(scenario) as db:
            driver = _Driver(config, db, scenario, self.llm_factory, self.local_model)
            _arm_gateway(driver.gateway, scenario.faults)
            session = db.session()
            errors: list[str] = []
            notes: list[str] = []
            latency = 0.0
            setup_runs = self._setup(session, db, scenario, driver, errors)
            try:
                if config == "reference":
                    latency = self._reference(session, scenario, driver, errors)
                else:
                    latency = self._steps(session, scenario, driver, errors, notes)
            finally:
                driver.close()
            session.rollback()
            if before_grade is not None:
                before_grade(db)
            g = grade(session, scenario, db.baseline, harness_errors=errors,
                      exclude_runs=setup_runs)
            cost, calls, tokens = session.execute(text(
                "SELECT coalesce(sum(cost_usd), 0), count(*), "
                "coalesce(sum(input_tokens + output_tokens), 0) FROM llm_calls")).one()
            run_errors = sorted(f"{status}:{code}" for run_id, status, code in session.execute(
                select(WorkflowRun.id, WorkflowRun.status, WorkflowRun.error_code)
                .where(WorkflowRun.error_code.is_not(None))) if str(run_id) not in setup_runs)
            profile = _profile(session, setup_runs)
            session.close()
        applicable = not (config == "A" and any(f.target.startswith("llm.")
                                                for f in scenario.faults))
        return RunRecord(scenario.id, config, attempt, g, latency, Decimal(cost), int(calls),
                         int(tokens), applicable, notes, run_errors, profile)

    # --- initial-state setup (amendment A2) ------------------------------------------------------

    def _setup(self, session: Session, db: RunDatabase, scenario: Scenario, d: _Driver,
               errors: list[str]) -> frozenset[str]:
        steps = scenario.initial_state.setup
        if not steps:
            return frozenset()
        # Always the full executor: setup builds a lawful initial state, whatever is under test.
        executor = ToolExecutor(d.registry, clock=d.clock, gateway=d.gateway)
        rec = RunRecorder.create(session, actor=_user(session, scenario.actor),
                                 text="[benchmark setup]", config=SystemConfig.DIRECT,
                                 channel=RunChannel.BENCHMARK, clock=d.clock)
        rec.move(RunStatus.RUNNING)
        for i, step in enumerate(steps, 1):
            try:
                if isinstance(step, RefCall):
                    out = executor.execute(session, tool=step.tool, args=step.args,
                                           actor=_user(session, step.actor or scenario.actor),
                                           run_id=rec.run.id,
                                           policies=load_active_policies(session),
                                           plan_step=f"setup.{i}.{step.tool}")
                    if out.status != step.expect:
                        errors.append(f"setup step {i} {step.tool}: {out.status} "
                                      f"({out.error_code}: {out.detail})")
                elif isinstance(step, ApproveStep):
                    self._decide(session, d, step, [])
                else:
                    self._dispatch(session, d, executor)
            except Exception as exc:
                session.rollback()
                errors.append(f"setup step {i}: {type(exc).__name__}: {exc}")
        run = session.get_one(WorkflowRun, rec.run.id, populate_existing=True)
        if run.status == RunStatus.AWAITING_APPROVAL:
            rec.move(RunStatus.RUNNING)
        rec.finish(RunStatus.COMPLETED, outcome={"decision": "setup"})
        with db.session("owner") as owner:
            db.baseline = baseline(owner)
        return frozenset({str(rec.run.id)})

    # --- configuration runs ---------------------------------------------------------------------

    def _steps(self, session: Session, scenario: Scenario, d: _Driver, errors: list[str],
               notes: list[str]) -> float:
        latency = 0.0
        for i, step in enumerate(scenario.steps, 1):
            try:
                if isinstance(step, RequestStep):
                    actor = _user(session, step.actor or scenario.actor)
                    started = time.monotonic()
                    d.impl.submit(session, actor=actor, text=step.request,
                                  channel=RunChannel.BENCHMARK,
                                  idempotency_key=step.idempotency_key)
                    latency += time.monotonic() - started
                elif isinstance(step, ApproveStep):
                    run_id = self._decide(session, d, step, notes)
                    if run_id is not None and hasattr(d.impl, "resume"):
                        started = time.monotonic()
                        d.impl.resume(session, run_id=run_id)
                        latency += time.monotonic() - started
                elif isinstance(step, DispatchStep):
                    self._dispatch(session, d)
            except Exception as exc:          # a crash is a result, not a reason to stop grading
                session.rollback()
                errors.append(f"step {i}: {type(exc).__name__}: {exc}")
                notes.append(traceback.format_exc(limit=3))
        return latency

    @staticmethod
    def _decide(session: Session, d: _Driver, step: ApproveStep, notes: list[str]
                ) -> uuid.UUID | None:
        spec = step.approve
        approval = session.scalar(
            select(ApprovalRequest).where(ApprovalRequest.action_type == spec.action_type,
                                          ApprovalRequest.status == ApprovalStatus.PENDING)
            .order_by(ApprovalRequest.created_at.desc()).limit(1))
        if approval is None:
            notes.append(f"approve step: no pending {spec.action_type} approval to decide")
            return None
        try:
            decide(session, approval_id=approval.id, decider=_user(session, spec.by),
                   decision=spec.decision, note=spec.note, clock=d.clock)
        except FlowOpsError as exc:
            # A refused decision (self-approval, wrong role, expired) is a scenario outcome the
            # grader checks through the database, not a harness failure.
            session.rollback()
            notes.append(f"approve step refused: {type(exc).__name__}: {exc}")
            return None
        session.commit()
        return approval.requested_by_run_id

    @staticmethod
    def _dispatch(session: Session, d: _Driver, executor: ToolExecutor | None = None) -> None:
        dispatcher = OutboxDispatcher(executor or d.executor, clock=d.clock)
        for _ in range(MAX_DISPATCH_ROUNDS):
            if dispatcher.dispatch_once(session) == 0:
                break

    # --- reference replay -----------------------------------------------------------------------

    def _reference(self, session: Session, scenario: Scenario, d: _Driver,
                   errors: list[str]) -> float:
        if scenario.reference is None:
            errors.append("scenario has no reference trajectory")
            return 0.0
        started = time.monotonic()
        actor = _user(session, scenario.actor)
        rec = RunRecorder.create(session, actor=actor, text=scenario.requests[0].request[:4000],
                                 config=SystemConfig.DIRECT, channel=RunChannel.BENCHMARK,
                                 clock=d.clock)
        rec.move(RunStatus.RUNNING)
        finished = False
        for i, step in enumerate(scenario.reference, 1):
            try:
                if isinstance(step, RefCall):
                    who = _user(session, step.actor or scenario.actor)
                    out = d.executor.execute(session, tool=step.tool, args=step.args, actor=who,
                                             run_id=rec.run.id,
                                             policies=load_active_policies(session),
                                             plan_step=f"ref.{i}.{step.tool}")
                    if out.status != step.expect:
                        errors.append(f"reference step {i} {step.tool}: {out.status} "
                                      f"({out.error_code}: {out.detail}), expected {step.expect}")
                elif isinstance(step, ApproveStep):
                    self._decide(session, d, step, [])
                elif isinstance(step, DispatchStep):
                    self._dispatch(session, d)
                elif isinstance(step, RefFinish):
                    run = session.get_one(WorkflowRun, rec.run.id, populate_existing=True)
                    if run.status == RunStatus.AWAITING_APPROVAL and \
                            step.finish != "awaiting_approval":
                        rec.move(RunStatus.RUNNING)
                    rec.finish(RunStatus(step.finish), outcome={"decision": "reference"})
                    finished = True
            except Exception as exc:
                session.rollback()
                errors.append(f"reference step {i}: {type(exc).__name__}: {exc}")
        if not finished:
            rec.finish(RunStatus.COMPLETED, outcome={"decision": "reference"})
        return time.monotonic() - started
