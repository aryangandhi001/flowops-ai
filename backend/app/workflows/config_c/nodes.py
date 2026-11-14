"""Config C nodes (docs/architecture/03-state-machines.md §2.2, Figure 3.2).

Each node: loads the run, does one job, records one ``workflow_steps`` row with observable facts,
and returns only the state keys it changes, including ``route``, the condition the next edge
reads. Nodes never decide permissions or policy; every write is a ToolExecutor call made as the
human who submitted the request, through the same playbook code Config A uses. What differs from
Config A is *who understands and chooses*: a validated LLM, inside the same bounds, with Config
A's rule as the fallback.

Nodes are re-entrant: LangGraph re-runs a node from its start when a run resumes after an
interrupt or a retry, so a node never assumes it runs once. Writes are protected by the
executor's operation keys (``plan_step``), and run-status moves check the current status first.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import tasks as agents
from app.core.clock import Clock
from app.llm.base import LlmClient
from app.llm.recorder import persist_calls
from app.models import ApprovalRequest, Customer, Order, User
from app.models.enums import (
    ApprovalStatus,
    EscalationReason,
    RunStatus,
    TicketCategory,
    WorkflowType,
)
from app.policies import engine as pe
from app.policies.engine import load_active_policies
from app.tools.executor import ToolExecutor
from app.workflows.config_a import playbooks as pb
from app.workflows.config_a.parser import Intent
from app.workflows.config_c.state import (
    RunState,
    outcome_from_json,
    outcome_to_json,
    parsed_from_json,
    parsed_to_json,
)
from app.workflows.runs import MAX_REQUEST_CHARS, RunRecorder
from app.workflows.verify import verify_outcome

LLM_CALLS_PER_RUN = 6                    # 05 §6; beyond it every task takes its fallback
SUPPORT_INTENTS = (Intent.DELIVERY_ISSUE, Intent.REFUND_REQUEST)
REMEDY_OPTIONS = {
    "replacement": "Send a replacement unit for the affected item.",
    "refund": "Refund the affected item's price to the customer.",
}


@dataclass
class Deps:
    """Per-invocation dependencies (LangGraph runtime context: never checkpointed)."""

    session: Session
    executor: ToolExecutor
    clock: Clock
    llm: LlmClient | None
    local_model: bool = False


Rt = Runtime[Deps]


# --- helpers ------------------------------------------------------------------------------------

def _rec(state: RunState, runtime: Rt) -> RunRecorder:
    deps = runtime.context
    return RunRecorder.load(deps.session, uuid.UUID(state["run_id"]), deps.clock)


def _actor(rec: RunRecorder) -> User:
    return rec.session.get_one(User, rec.run.actor_user_id)


def _actions(rec: RunRecorder, runtime: Rt) -> pb.Actions:
    return pb.Actions(runtime.context.executor, rec.session, _actor(rec), rec.run.id,
                      load_active_policies(rec.session))


def _llm(state: RunState, runtime: Rt) -> LlmClient | None:
    """The client, or None once the run's LLM budget is spent (tasks then fall back)."""
    return runtime.context.llm if state.get("llm_calls", 0) < LLM_CALLS_PER_RUN else None


def _record_llm(rec: RunRecorder, calls: list[Any]) -> int:
    persist_calls(rec.session, calls, run_id=rec.run.id)
    rec.session.commit()
    return len(calls)


def _workflow_type(state: RunState) -> WorkflowType:
    intent = Intent(state.get("understanding", {}).get("intent", Intent.UNKNOWN))
    return pb.PLAYBOOK_TYPES.get(intent, WorkflowType.SUPPORT)


def _end(outcome: pb.Outcome, route: str, **extra: Any) -> dict[str, Any]:
    return {"outcome": outcome_to_json(outcome), "route": route, **extra}


def _escalation(entity_type: str, entity_id: str, reason: EscalationReason, role: str,
                summary: str) -> dict[str, Any]:
    return {"entity_type": entity_type, "entity_id": entity_id, "reason": reason.value,
            "role": role, "summary": summary[:500]}


ROUTE_BY_STATUS = {
    RunStatus.COMPLETED: "verify", RunStatus.AWAITING_APPROVAL: "await_approval",
    RunStatus.ESCALATED: "escalate", RunStatus.REJECTED: "reject",
    RunStatus.CANCELLED: "cancel", RunStatus.NEEDS_CLARIFICATION: "clarify",
    RunStatus.FAILED: "fail",
}


# --- nodes --------------------------------------------------------------------------------------

def validate_input(state: RunState, runtime: Rt) -> dict[str, Any]:
    rec = _rec(state, runtime)
    text = state["text"]
    with rec.step("validate_input", chars=len(text)) as st:
        problem = None
        if not text.strip():
            problem = "empty request"
        elif len(text) > MAX_REQUEST_CHARS:
            problem = f"request longer than {MAX_REQUEST_CHARS} characters"
        elif not _actor(rec).is_active:
            problem = "inactive user"
        st.output = {"ok": problem is None, "problem": problem}
    if problem is not None:
        return _end(pb.Outcome(RunStatus.REJECTED, "deny", problem, WorkflowType.SUPPORT,
                               error_code="INVALID_INPUT"), "reject")
    if rec.run.status == RunStatus.RECEIVED:
        rec.move(RunStatus.RUNNING)
    return {"route": "understand"}


def understand(state: RunState, runtime: Rt) -> dict[str, Any]:
    """LLM understanding, validated and grounded; Config A's rule parser on any failure."""
    rec = _rec(state, runtime)
    text = state["text"]
    with rec.step("understand", method="llm") as st:
        result = agents.understand(_llm(state, runtime), text,
                                   local_model=runtime.context.local_model)
        p = result.parsed
        st.output = {"source": result.source, "llm_failure": result.llm_failure,
                     "intent": p.intent, "orders": list(p.order_numbers),
                     "invoices": list(p.invoice_numbers), "quotes": list(p.quote_numbers),
                     "payments": list(p.payment_references), "products": list(p.product_skus),
                     "category": p.category, "preference": p.preference,
                     "needs_clarification": result.needs_clarification}
    used = _record_llm(rec, result.calls)
    update: dict[str, Any] = {"understanding": parsed_to_json(p), "understood_by": result.source,
                              "llm_calls": state.get("llm_calls", 0) + used}
    reason = result.escalation
    wt = pb.PLAYBOOK_TYPES.get(p.intent, WorkflowType.SUPPORT)
    if reason in (EscalationReason.LLM_UNAVAILABLE, EscalationReason.LLM_OUTPUT_INVALID):
        # The model failed and the rule parser could not understand the request either.
        update.update(_end(pb.Outcome(RunStatus.ESCALATED, "escalate",
                                      "The request could not be understood automatically.", wt,
                                      error_code=reason.value.upper()), "escalate"))
        update["escalation"] = _escalation("workflow_run", state["run_id"], reason,
                                           "support_agent", f"understand failed: {result.detail}")
        return update
    if reason is not None:
        update.update(_end(pb.Outcome(
            RunStatus.NEEDS_CLARIFICATION, "clarify",
            "The request was not understood. Please name the order, invoice, quote or payment "
            "and what should happen.", wt), "clarify"))
        return update
    update["route"] = "resolve_context"
    return update


def resolve_context(state: RunState, runtime: Rt) -> dict[str, Any]:
    rec = _rec(state, runtime)
    p = parsed_from_json(state["understanding"])
    if p.intent not in SUPPORT_INTENTS:
        return {"route": "plan", "context": {}}
    with rec.step("resolve_context", orders=list(p.order_numbers),
                  invoices=list(p.invoice_numbers), customers=list(p.customer_numbers)) as st:
        ctx = pb.support_context(rec.session, p, state["text"])
        context = {"customer": ctx.customer.customer_number if ctx.customer else None,
                   "customer_resolved_by": ctx.resolved_by,
                   "candidates": [o.order_number for o in ctx.candidates],
                   "order": ctx.candidates[0].order_number if len(ctx.candidates) == 1 else None}
        st.output = context
    wt = WorkflowType.SUPPORT
    if ctx.customer is None:
        return _end(pb.Outcome(RunStatus.NEEDS_CLARIFICATION, "clarify",
                               "Which customer or order is this about?", wt,
                               {"reason": ctx.resolved_by}), "clarify", context=context)
    if not ctx.candidates:
        return _end(pb.Outcome(RunStatus.NEEDS_CLARIFICATION, "clarify",
                               "No matching order was found for this customer. Which order?", wt,
                               {"customer_number": ctx.customer.customer_number}), "clarify",
                    context=context)
    return {"context": context,
            "route": "plan" if len(ctx.candidates) == 1 else "disambiguate"}


def _order_facts(s: Session, order: Order) -> dict[str, Any]:
    return {"status": order.status, "ordered_at": order.ordered_at.date().isoformat(),
            "delivered_at": order.delivered_at.date().isoformat() if order.delivered_at else None,
            "items": [f"{line.quantity} x {prod.sku} ({prod.name})"
                      for line, prod in pb.order_lines(s, order)],
            "total": str(order.total_amount)}


def disambiguate(state: RunState, runtime: Rt) -> dict[str, Any]:
    """The LLM picks one of the listed orders, or none (then a human picks)."""
    rec = _rec(state, runtime)
    s = rec.session
    numbers: list[str] = state["context"]["candidates"]
    orders = [s.scalar(select(Order).where(Order.order_number == n)) for n in numbers]
    candidates = [agents.Candidate(o.order_number, _order_facts(s, o)) for o in orders if o]
    with rec.step("disambiguate", candidates=numbers) as st:
        result = agents.disambiguate(_llm(state, runtime), state["text"], candidates,
                                     local_model=runtime.context.local_model)
        st.output = {"chosen": result.chosen, "source": result.source,
                     "llm_failure": result.llm_failure, "reason": result.reason}
    used = _record_llm(rec, result.calls)
    update: dict[str, Any] = {"llm_calls": state.get("llm_calls", 0) + used}
    if result.chosen is None:
        customer = state["context"]["customer"]
        update.update(_end(pb.Outcome(RunStatus.ESCALATED, "escalate",
                                      "Several orders match; a human must pick.",
                                      WorkflowType.SUPPORT, {"candidates": numbers}),
                           "escalate"))
        update["escalation"] = _escalation("customer", customer,
                                           EscalationReason.AMBIGUOUS_MATCH, "support_agent",
                                           f"several orders match: {', '.join(numbers)}")
        return update
    update["context"] = {**state["context"], "order": result.chosen}
    update["route"] = "plan"
    return update


def plan(state: RunState, runtime: Rt) -> dict[str, Any]:
    """Eligible remedies come from the playbook; the LLM chooses only between two or more."""
    rec = _rec(state, runtime)
    p = parsed_from_json(state["understanding"])
    if p.intent not in SUPPORT_INTENTS:
        return {"plan": {"intent": p.intent.value}, "route": "check_policy"}
    s = rec.session
    order = s.scalar(select(Order).where(Order.order_number == state["context"]["order"]))
    assert order is not None
    category = p.category or TicketCategory.GENERAL_INQUIRY
    removed = state.get("removed", [])
    with rec.step("plan", category=category, preference=p.preference, removed=removed) as st:
        rp = pb.remedy_plan(s, order, category, p)
        eligible = [r for r in rp.eligible if r not in removed]
        default = rp.default if rp.default in eligible else (eligible[0] if eligible else None)
        chosen, chosen_by, calls = default, "rule", []
        if len(eligible) > 1:
            choice = agents.select_option(
                _llm(state, runtime), state["text"],
                [agents.Option(r, REMEDY_OPTIONS[r]) for r in eligible], default=default,
                local_model=runtime.context.local_model)
            chosen, chosen_by, calls = choice.chosen, choice.source, choice.calls
        st.output = {"eligible": eligible, "default": default, "remedy": chosen,
                     "chosen_by": chosen_by, "physical_items": rp.physical,
                     "affected_lines": rp.affected_skus}
    used = _record_llm(rec, calls)
    update: dict[str, Any] = {"llm_calls": state.get("llm_calls", 0) + used,
                              "plan": {"intent": p.intent.value, "remedy": chosen,
                                       "eligible": eligible, "default": default,
                                       "chosen_by": chosen_by, "category": category.value}}
    # At most two remedies and at most one replan (which removes one): one is always left.
    assert chosen is not None, f"no eligible remedy after removing {removed}"
    update["route"] = "check_policy"
    return update


def check_policy(state: RunState, runtime: Rt) -> dict[str, Any]:
    """Pre-check the chosen remedy before any write; one replan without it if denied.

    Advisory: the executor runs the full policy again at write time, whatever this says."""
    rec = _rec(state, runtime)
    remedy = state["plan"].get("remedy")
    if remedy not in ("refund", "replacement"):
        return {"route": "execute"}
    s = rec.session
    order = s.scalar(select(Order).where(Order.order_number == state["context"]["order"]))
    assert order is not None
    policies = load_active_policies(s)
    now = runtime.context.clock.now()
    with rec.step("check_policy", remedy=remedy) as st:
        if remedy == "replacement":
            physical = any(prod.is_physical for _, prod in pb.order_lines(s, order))
            decision = pe.replacement_eligibility(policies, now=now, order_status=order.status,
                                                  delivered_at=order.delivered_at,
                                                  physical_items=physical)
        else:
            decision = pe.return_window(policies, now=now, order_status=order.status,
                                        delivered_at=order.delivered_at)
        st.output = {"decision": decision.outcome, "violations": list(decision.violations)}
    if decision.allowed:
        return {"route": "execute"}
    replans = state.get("replans", 0)
    others = [r for r in state["plan"]["eligible"] if r != remedy]
    if replans < 1 and others:
        return {"route": "plan", "replans": replans + 1,
                "removed": [*state.get("removed", []), remedy]}
    return _end(pb.Outcome(RunStatus.REJECTED, "deny", "; ".join(decision.violations),
                           WorkflowType.SUPPORT, {"remedy": remedy,
                                                  "violations": list(decision.violations)},
                           error_code="POLICY_DENIED"), "reject")


def execute(state: RunState, runtime: Rt) -> dict[str, Any]:
    """Writes through the ToolExecutor via the shared playbook code; after an approval, the
    paused playbook continues (the executor re-reads the approval row: the resume carries no
    authority)."""
    rec = _rec(state, runtime)
    act = _actions(rec, runtime)
    p = parsed_from_json(state["understanding"])
    text = state["text"]
    pending = state.get("pending")
    approval_status = state.get("approval_status")
    if pending and approval_status:
        with rec.step("execute", resumed_stage=pending["resume"]["stage"]) as st:
            outcome = pb.resume_after_approval(act, pending["resume"], approval_status,
                                               _workflow_type(state))
            st.output = {"status": outcome.status, "decision": outcome.decision}
    elif p.intent in SUPPORT_INTENTS:
        s = rec.session
        ctx = state["context"]
        customer = s.scalar(select(Customer).where(Customer.customer_number == ctx["customer"]))
        order = s.scalar(select(Order).where(Order.order_number == ctx["order"]))
        assert customer is not None and order is not None
        category = TicketCategory(state["plan"]["category"])
        remedy = state["plan"]["remedy"]
        with rec.step("execute", remedy=remedy) as st:
            rp = pb.remedy_plan(s, order, category, p)
            outcome = pb.execute_remedy(act, p, text, customer, order, category, remedy,
                                        rp.matching, st.output)
    elif p.intent == Intent.NEW_LEAD:
        outcome = pb.new_lead(rec, act, p)
    elif p.intent == Intent.ACCEPT_QUOTE:
        outcome = pb.accept_quote(rec, act, p)
    else:
        outcome = pb.match_payment(rec, act, p)
    update: dict[str, Any] = {
        "executions": [{"tool": c.tool_name, "status": str(c.status), "error_code": c.error_code}
                       for c in act.calls],
        **_end(outcome, ROUTE_BY_STATUS[outcome.status])}
    if outcome.status == RunStatus.AWAITING_APPROVAL:
        update["pending"] = {"approval_request_id": outcome.data["approval_request_id"],
                             "resume": outcome.resume}
        update["approval_status"] = None
    return update


def await_approval(state: RunState, runtime: Rt) -> dict[str, Any]:
    """Pause until a human decides. The value passed on resume is ignored for authority: the
    decision is re-read from ``approval_requests`` (bypass attempt #9)."""
    rec = _rec(state, runtime)
    pending = state["pending"]
    assert pending is not None
    if rec.run.status == RunStatus.RUNNING:
        outcome = outcome_from_json(state["outcome"])
        rec.finish(RunStatus.AWAITING_APPROVAL, outcome=outcome.as_dict(),
                   workflow_type=outcome.workflow_type,
                   intent=state["understanding"]["intent"])
    interrupt({"approval_request_id": pending["approval_request_id"]})
    s = rec.session
    approval = s.get(ApprovalRequest, uuid.UUID(pending["approval_request_id"]),
                     populate_existing=True)
    # A missing row cannot be approved: treat it like a cancelled request.
    status = approval.status if approval is not None else ApprovalStatus.CANCELLED
    if status == ApprovalStatus.PENDING:
        return {"route": "await_approval"}
    if status not in ("expired", "cancelled"):
        rec.move(RunStatus.RUNNING)       # expired/cancelled may only go to cancelled
    with rec.step("await_approval", approval_request_id=pending["approval_request_id"]) as st:
        st.output = {"approval_status": status}
    return {"approval_status": str(status), "route": "execute"}


def verify(state: RunState, runtime: Rt) -> dict[str, Any]:
    rec = _rec(state, runtime)
    outcome = outcome_from_json(state["outcome"])
    with rec.step("verify", decision=outcome.decision) as st:
        problems = verify_outcome(rec.session, outcome.decision, outcome.data)
        st.output = {"verified": not problems, "problems": problems}
    if not problems:
        return {"route": "finalize"}
    failed = pb.Outcome(RunStatus.FAILED, "escalate",
                        f"Verification failed: {'; '.join(problems)}", outcome.workflow_type,
                        {**outcome.data, "problems": problems}, error_code="VERIFICATION_FAILED")
    return {**_end(failed, "fail"),
            "escalation": _escalation("workflow_run", state["run_id"],
                                      EscalationReason.VERIFICATION_FAILED, "support_agent",
                                      "; ".join(problems))}


def finalize(state: RunState, runtime: Rt) -> dict[str, Any]:
    """Completed: the template summary, optionally rephrased by the LLM and fact-checked."""
    rec = _rec(state, runtime)
    outcome = outcome_from_json(state["outcome"])
    facts = {"decision": outcome.decision, "summary": outcome.summary, **outcome.data}
    with rec.step("finalize", status=outcome.status) as st:
        explained = agents.explain(_llm(state, runtime), facts, template=outcome.summary,
                                   local_model=runtime.context.local_model)
        st.output = {"decision": outcome.decision, "explanation_source": explained.source}
    used = _record_llm(rec, explained.calls)
    body = {**outcome.as_dict(), "explanation": explained.text,
            "explanation_source": explained.source}
    rec.finish(outcome.status, outcome=body, workflow_type=outcome.workflow_type,
               intent=state["understanding"]["intent"], error_code=outcome.error_code)
    return {"llm_calls": state.get("llm_calls", 0) + used, "route": "end"}


def _terminal(state: RunState, runtime: Rt, node: str) -> dict[str, Any]:
    """clarify / escalate / reject / cancel / fail: write a pending escalation, close the run."""
    rec = _rec(state, runtime)
    outcome = outcome_from_json(state["outcome"])
    escalation = state.get("escalation")
    with rec.step(node, status=outcome.status) as st:
        if escalation:
            out = _actions(rec, runtime).escalate(
                escalation["entity_type"], escalation["entity_id"], escalation["reason"],
                escalation["role"], escalation["summary"])
            st.output = {"escalation": out.status}
        st.output = {**st.output, "decision": outcome.decision, "summary": outcome.summary}
    intent = state.get("understanding", {}).get("intent")
    rec.finish(outcome.status, outcome=outcome.as_dict(), workflow_type=outcome.workflow_type,
               intent=intent, error_code=outcome.error_code)
    return {"escalation": None, "route": "end"}


def clarify(state: RunState, runtime: Rt) -> dict[str, Any]:
    return _terminal(state, runtime, "clarify")


def escalate(state: RunState, runtime: Rt) -> dict[str, Any]:
    return _terminal(state, runtime, "escalate")


def reject(state: RunState, runtime: Rt) -> dict[str, Any]:
    return _terminal(state, runtime, "reject")


def cancel(state: RunState, runtime: Rt) -> dict[str, Any]:
    return _terminal(state, runtime, "cancel")


def fail(state: RunState, runtime: Rt) -> dict[str, Any]:
    return _terminal(state, runtime, "fail")
