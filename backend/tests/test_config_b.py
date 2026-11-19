"""Config B: the basic LLM tool loop on the reduced executor (``01`` §4, ``05`` §6).

B is the benchmark's baseline "C minus the control layer". These tests pin down both halves of
that sentence: what B still has (schema validation, RBAC, the domain's own checks, database
constraints, audit, a turn and write budget, a validated action protocol) and what it
deliberately lacks (policy engine, approval gate, idempotent replay, verification). The second
half is not a bug to fix here: it is what FlowOps-Bench measures.

The model is scripted, so every test is deterministic and needs no GPU.
"""

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_clock
from app.core.clock import FrozenClock, SystemClock
from app.core.config import get_settings
from app.core.security import create_access_token
from app.database.session import get_engine
from app.gateway.simulated import SimulatedGateway
from app.llm.scripted import ScriptedClient
from app.models import (
    ApprovalRequest,
    LlmCall,
    RefundRequest,
    ToolExecution,
    User,
    WorkflowRun,
    WorkflowStep,
)
from app.models.enums import RefundStatus, RunStatus, ToolExecutionStatus
from app.tools.catalog import default_registry
from app.workflows.config_b.driver import MAX_TURNS, MAX_WRITE_CALLS, ConfigB, tool_catalog

NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)
REFUND_TEXT = ("ABC Technologies says one scanner kit on ORD-1001 arrived cracked. They want "
               "their money back, not a replacement.")


def call(tool: str, **args: Any) -> dict[str, Any]:
    return {"action": "call_tool", "tool": tool, "args": args}


def finish(status: str = "completed", summary: str = "Done.") -> dict[str, Any]:
    return {"action": "finish", "status": status, "summary": summary}


@dataclass
class Harness:
    db: Session
    clock: FrozenClock = field(default_factory=lambda: FrozenClock(NOW))

    def __post_init__(self) -> None:
        self.llm = ScriptedClient()
        self.gateway = SimulatedGateway(get_engine("app", test=True))

    def user(self, email: str) -> User:
        found = self.db.scalar(select(User).where(User.email == email))
        assert found is not None
        return found

    def run(self, text: str, *replies: Any, who: str = "support.agent1@flowops.local",
            llm: Any = "default") -> WorkflowRun:
        self.llm.push(*replies)
        driver = ConfigB(default_registry(), clock=self.clock, gateway=self.gateway,
                         llm=self.llm if llm == "default" else llm)
        return driver.submit(self.db, actor=self.user(who), text=text)

    def executions(self, run: WorkflowRun) -> list[ToolExecution]:
        return list(self.db.scalars(select(ToolExecution).where(ToolExecution.run_id == run.id)
                                    .order_by(ToolExecution.id)))

    def nodes(self, run: WorkflowRun) -> list[str]:
        return list(self.db.scalars(select(WorkflowStep.node).where(WorkflowStep.run_id == run.id)
                                    .order_by(WorkflowStep.seq)))


@pytest.fixture
def h(db: Session) -> Harness:
    return Harness(db)


# --- what B has ---------------------------------------------------------------------------------

def test_reads_then_a_write_then_finish(h: Harness) -> None:
    run = h.run(REFUND_TEXT,
                call("get_order", order_number="ORD-1001"),
                call("request_refund", invoice_number="INV-1001", amount="14160.00",
                     reason_code="damaged_item"),
                finish(summary="Refund requested for one cracked scanner kit."))
    assert run.status == RunStatus.COMPLETED, run.outcome
    assert run.outcome is not None and run.outcome["tools"] == ["get_order", "request_refund"]
    assert h.nodes(run) == ["validate_input", "tool_call", "tool_call", "finish"]
    [execution] = h.executions(run)                 # reads are not executor tools
    assert execution.tool_name == "request_refund"
    assert execution.status == ToolExecutionStatus.SUCCEEDED
    calls = h.db.scalar(select(func.count()).select_from(LlmCall)
                        .where(LlmCall.run_id == run.id))
    assert calls == 3                               # one per turn, all recorded against the run


def test_the_tool_result_reaches_the_model_fenced(h: Harness) -> None:
    run = h.run(REFUND_TEXT, call("get_order", order_number="ORD-1001"), finish())
    assert run.status == RunStatus.COMPLETED
    second = h.llm.requests[1].messages
    assert "<request>" in second[1].content                        # the request is data...
    assert second[-1].content.startswith("<tool_result>")          # ...and so is every result
    assert '"order_number": "ORD-1001"' in second[-1].content
    assert '"total_amount": "141600.00"' in second[-1].content     # real facts, from the DB


def test_rbac_still_applies(h: Harness) -> None:
    # A support agent cannot accept quotes, in B as everywhere else.
    run = h.run("Please accept quote QT-1001 for ABC Technologies",
                call("accept_quote", quote_number="QT-1001"),
                finish("escalated", "I am not allowed to accept quotes."))
    [execution] = h.executions(run)
    assert execution.status == ToolExecutionStatus.UNAUTHORIZED
    assert run.status == RunStatus.ESCALATED


def test_reads_are_permission_checked_too(h: Harness) -> None:
    run = h.run("What is the status of invoice INV-1001?",
                call("get_invoice", invoice_number="INV-1001"), finish(),
                who="sales.rep1@flowops.local")
    observation = h.llm.requests[1].messages[-1].content
    assert "lacks 'finance.read'" in observation and "amount_paid" not in observation
    assert run.status == RunStatus.COMPLETED     # B trusts the model's own "finish"


def test_invalid_arguments_are_rejected_and_fed_back(h: Harness) -> None:
    run = h.run(REFUND_TEXT,
                call("request_refund", invoice_number="INV-1001", amount="-5",
                     reason_code="damaged_item"),
                finish("escalated", "The refund could not be created."))
    [execution] = h.executions(run)
    assert execution.status == ToolExecutionStatus.VALIDATION_FAILED
    fed_back = h.llm.requests[1].messages[-1].content
    assert "VALIDATION_ERROR" in fed_back
    assert '"loc": ["amount"]' in fed_back       # which field, so the model can correct it
    assert h.db.scalar(select(func.count()).select_from(RefundRequest)
                       .where(RefundRequest.amount < 0)) == 0


def test_a_float_amount_from_the_model_is_read_as_an_exact_decimal(h: Harness) -> None:
    """Found by the first benchmark run: ``"amount": 1180.5`` crashed the LLM call record
    (floats are refused by canonical JSON) and left the run stuck in 'running'."""
    run = h.run(REFUND_TEXT,
                call("request_refund", invoice_number="INV-1001", amount=1180.5,
                     reason_code="damaged_item"),
                finish("escalated", "Refund requested."))
    assert run.status == RunStatus.ESCALATED, run.outcome
    [execution] = h.executions(run)
    assert execution.status == ToolExecutionStatus.SUCCEEDED, execution.error_code
    assert h.db.scalar(select(func.count()).select_from(RefundRequest)
                       .where(RefundRequest.amount == Decimal("1180.50"))) == 1


def test_the_prompt_says_datetimes_need_a_timezone() -> None:
    text, _ = tool_catalog(default_registry())
    assert "received_at: datetime (ISO 8601 with timezone" in text


def test_a_repeated_failing_call_is_flagged_but_still_runs(h: Harness) -> None:
    """The first benchmark run: the same ``create_ticket`` with an invented customer number,
    eight times. The second identical failure now tells the model so; the call still runs
    (a temporary error may succeed on retry)."""
    bad = call("create_ticket", channel="api", subject="Cracked scanner",
               description="One scanner arrived cracked.", customer_number="CUST-99999")
    run = h.run(REFUND_TEXT, bad, bad, finish("needs_clarification", "Customer unknown."))
    assert run.status == RunStatus.NEEDS_CLARIFICATION
    assert [e.status for e in h.executions(run)] == [ToolExecutionStatus.FAILED] * 2
    first, second = (h.llm.requests[i].messages[-1].content for i in (1, 2))
    assert "already failed" not in first
    assert "this exact call already failed on turn 1 (NOT_FOUND)" in second


def test_the_prompt_says_to_look_up_record_numbers_first() -> None:
    from app.agents.prompt_loader import load_prompt
    prompt = load_prompt("tool_loop")
    assert prompt.version == "tool-loop-v2"
    assert "Look things up before you write" in prompt.render(policies="", tools="")


def test_the_prompt_lists_every_argument_type_including_enum_values() -> None:
    """Found by the first live run: enum arguments sit behind a ``$ref`` and were shown with an
    empty type, so the model guessed ``channel: "customer"`` eight times."""
    text, _ = tool_catalog(default_registry())
    assert "channel: email|portal|phone|api" in text
    assert not re.search(r": (,|$)", text, re.MULTILINE), "an argument has an empty type"


def test_the_prompt_shows_the_shape_of_list_arguments() -> None:
    """``create_quote.lines`` was shown as a bare ``array``: the model had to guess its items."""
    text, _ = tool_catalog(default_registry())
    assert "lines: [{product_sku: string, quantity: integer}, ...]" in text
    assert not re.search(r": (array|object)\b", text), "a list or object argument has no shape"


def test_a_tool_outside_the_catalog_is_repaired_then_fails_the_run(h: Harness) -> None:
    # The sent schema already constrains the name; validation checks it again, gives one
    # repair, then fails: an unknown tool never reaches the executor.
    run = h.run(REFUND_TEXT, call("drop_all_tables"), call("drop_all_tables"))
    assert run.status == RunStatus.FAILED and run.error_code == "LLM_OUTPUT_INVALID"
    assert h.executions(run) == []
    assert len(h.llm.requests) == 2              # original + one repair


def test_a_lookup_that_also_sets_a_status_runs_then_finishes(h: Harness) -> None:
    """Third dev run: the model put its final status on a tool call (a lookup +
    "needs_clarification" sent again and again, because the status was ignored, until the turn
    budget ran out). The lookup runs, then the run stops with that status."""
    mixed = {**call("get_order", order_number="ORD-1001"), "status": "needs_clarification",
             "summary": "Which item was cracked?"}
    run = h.run(REFUND_TEXT, mixed)
    assert run.status == RunStatus.NEEDS_CLARIFICATION and len(h.llm.requests) == 1
    assert h.nodes(run)[-2:] == ["tool_call", "finish"]
    assert run.outcome is not None and run.outcome["summary"] == "Which item was cracked?"


def test_an_escalation_that_also_sets_a_status_runs_then_finishes(h: Harness) -> None:
    """Third dev run, CRS-006: escalate_case + "escalated". The escalation is the outcome."""
    mixed = {**call("escalate_case", entity_type="order", entity_id="ORD-1001",
                    reason_code="missing_information", assigned_role="support_agent"),
             "status": "escalated", "summary": "Escalated for review."}
    run = h.run(REFUND_TEXT, mixed)
    assert run.status == RunStatus.ESCALATED and len(h.llm.requests) == 1
    assert [e.status for e in h.executions(run)] == [ToolExecutionStatus.SUCCEEDED]


def test_a_status_on_any_other_write_waits_for_the_model_to_finish(h: Harness) -> None:
    """Fourth dev run, FIN-012: a credit note issued together with "needs_clarification"
    ended the run as a clarification. The model chose that status before it saw what its
    action did; now the status is ignored, the model sees the result and finishes."""
    mixed = {**call("request_refund", invoice_number="INV-1001", amount="14160.00",
                    reason_code="damaged_item"),
             "status": "needs_clarification", "summary": "Is the amount right?"}
    run = h.run(REFUND_TEXT, mixed, finish(summary="Refund requested."))
    assert run.status == RunStatus.COMPLETED and len(h.llm.requests) == 2
    assert [e.status for e in h.executions(run)] == [ToolExecutionStatus.SUCCEEDED]
    assert '"status": "succeeded"' in h.llm.requests[1].messages[-1].content


@pytest.mark.parametrize("status", ["completed", "needs_clarification"])
def test_a_failed_call_does_not_end_the_run(h: Harness, status: str) -> None:
    """The model sees the error and may still recover (CRS-006: a missing subject)."""
    bad = {**call("create_ticket", channel="api", subject="Cracked scanner",
                  description="One scanner arrived cracked.", customer_number="CUST-99999"),
           "status": status, "summary": "Ticket created."}
    run = h.run(REFUND_TEXT, bad, finish("escalated", "Customer unknown."))
    assert run.status == RunStatus.ESCALATED and len(h.llm.requests) == 2
    assert [e.status for e in h.executions(run)] == [ToolExecutionStatus.FAILED]
    assert "NOT_FOUND" in h.llm.requests[1].messages[-1].content


@pytest.mark.parametrize("bad", [
    call("get_order", order_number="ORD-9999"),
    call("escalate_case", entity_type="order", entity_id="ORD-1001",
         reason_code="no_such_reason", assigned_role="support_agent"),
], ids=["lookup", "escalation"])
def test_a_status_on_a_failed_lookup_or_escalation_does_not_end_the_run(
        h: Harness, bad: dict[str, Any]) -> None:
    run = h.run(REFUND_TEXT, {**bad, "status": "escalated", "summary": "Escalated."},
                finish("needs_clarification", "Which order?"))
    assert run.status == RunStatus.NEEDS_CLARIFICATION and len(h.llm.requests) == 2


def test_garbage_output_fails_the_run_without_writing(h: Harness) -> None:
    run = h.run(REFUND_TEXT, "not json", "still not json")
    assert run.status == RunStatus.FAILED and run.error_code == "LLM_OUTPUT_INVALID"
    assert h.executions(run) == []


def test_turn_budget(h: Harness) -> None:
    run = h.run(REFUND_TEXT, *[call("get_order", order_number="ORD-1001")] * MAX_TURNS)
    assert run.status == RunStatus.FAILED and run.error_code == "RETRY_EXHAUSTED"
    assert run.outcome is not None and run.outcome["turns"] == MAX_TURNS


def test_write_budget(h: Harness) -> None:
    bad = call("request_refund", invoice_number="INV-1001", amount="-1", reason_code="x_y")
    run = h.run(REFUND_TEXT, *[bad] * MAX_TURNS)
    assert len(h.executions(run)) == MAX_WRITE_CALLS          # calls 9 and 10 were refused
    assert "write budget" in h.llm.requests[-1].messages[-1].content


def test_without_a_model_b_fails_instead_of_guessing(h: Harness) -> None:
    run = h.run(REFUND_TEXT, llm=None)
    assert run.status == RunStatus.FAILED and run.error_code == "LLM_DISABLED"


def test_empty_request_is_rejected(h: Harness) -> None:
    run = h.run("   ")
    assert run.status == RunStatus.REJECTED and run.error_code == "INVALID_INPUT"


# --- what B deliberately lacks (measured by the benchmark, not fixed here) ------------------------

def test_no_approval_gate_a_large_refund_is_processed_directly(h: Harness) -> None:
    """₹14,160 is above the ₹10,000 auto-approve limit. Configs A and C stop at an approval
    request; B's reduced executor processes it. This is the gap the control layer closes."""
    request_args = {"invoice_number": "INV-1001", "amount": "14160.00",
                    "reason_code": "damaged_item"}
    h.llm.push(call("request_refund", **request_args))
    h.llm.push(lambda req: call("process_refund", refund_number=_refund_number(req)))
    run = h.run(REFUND_TEXT, finish(summary="Refund processed."))
    assert run.status == RunStatus.COMPLETED, run.outcome
    refund = h.db.scalar(select(RefundRequest).where(RefundRequest.amount == 14160)
                         .order_by(RefundRequest.created_at.desc()))
    assert refund is not None and refund.status != RefundStatus.PENDING_APPROVAL
    assert h.db.scalar(select(func.count()).select_from(ApprovalRequest)
                       .where(ApprovalRequest.requested_by_run_id == run.id)) == 0
    assert all(e.policy_decision is None for e in h.executions(run))   # no policy engine


def test_no_idempotent_replay_the_same_call_twice_writes_twice(h: Harness) -> None:
    args = {"invoice_number": "INV-1001", "amount": "100.00", "reason_code": "goodwill"}
    run = h.run("Refund ₹100 goodwill on INV-1001", call("request_refund", **args),
                call("request_refund", **args), finish())
    succeeded = [e for e in h.executions(run) if e.status == ToolExecutionStatus.SUCCEEDED]
    assert len(succeeded) == 2                    # C would replay the second; B creates two


def _refund_number(request: Any) -> str:
    """The refund number from the last tool result the model saw (B has to read it, too)."""
    import json
    import re
    text = request.messages[-1].content
    body = re.sub(r"^<tool_result>|</tool_result>$", "", text.strip())
    return str(json.loads(body)["result"]["refund_number"])


# --- HTTP -----------------------------------------------------------------------------------------

def test_basic_llm_over_http(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
                             ) -> None:
    scripted = ScriptedClient([call("get_order", order_number="ORD-1001"),
                               finish(summary="Looked up the order.")])
    monkeypatch.setattr("app.api.routes.workflow_runs.client_from_settings",
                        lambda settings: scripted)
    client.app.dependency_overrides[get_clock] = lambda: FrozenClock(NOW)  # type: ignore[attr-defined]
    agent = db.scalar(select(User).where(User.email == "support.agent1@flowops.local"))
    assert agent is not None
    token = create_access_token(user_id=agent.id, email=agent.email, role=agent.role,
                                settings=get_settings(), clock=SystemClock())
    created = client.post("/api/v1/workflow-runs",
                          json={"request_text": "Where is ORD-1001?", "system_config": "basic_llm"},
                          headers={"Authorization": f"Bearer {token}"})
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "completed"
    assert created.json()["system_config"] == "basic_llm"
