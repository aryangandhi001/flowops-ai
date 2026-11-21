"""ToolExecutor end to end on the refund path, against real PostgreSQL.

Covers Phase 3 required tests: #4 refund follows policy, #5 approval-gated refund does not execute
before approval, #6 repeated requests create no duplicate financial records, #7 invalid tool
arguments are rejected and audited, #8 a failed tool call is never reported as success, #9 a
policy violation blocks the operation. Seed data: INV-1001 (paid ₹1,41,600; ORD-1001 delivered
2026-10-08) and INV-1003 (delivered 2026-09-05, outside the 30-day window).
"""

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import factories as f
import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.approvals.service import decide
from app.audit.chain import verify_chain
from app.core.clock import FrozenClock
from app.core.errors import ForbiddenError, SelfApprovalForbiddenError
from app.database.session import get_engine
from app.gateway.simulated import SimulatedGateway
from app.models import (
    ApprovalRequest,
    AuditLog,
    CreditNote,
    Escalation,
    Invoice,
    RefundRequest,
    SimGatewayPayout,
    ToolExecution,
    User,
)
from app.models.enums import (
    ApprovalStatus,
    AuditOutcome,
    EscalationReason,
    InvoiceStatus,
    RefundStatus,
    ToolExecutionStatus,
)
from app.policies.engine import PolicySet, load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor
from app.tools.registry import HandlerResult, ToolRegistry, ToolSpec

S = ToolExecutionStatus
D = Decimal
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


def user(db: Session, email: str) -> User:
    found = db.scalar(select(User).where(User.email == email))
    assert found is not None
    return found


class Harness:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.clock = FrozenClock(NOW)
        self.gateway = SimulatedGateway(get_engine("app", test=True))
        self.executor = ToolExecutor(default_registry(), clock=self.clock, gateway=self.gateway)
        self.policies: PolicySet = load_active_policies(db)
        self.agent = user(db, "support.agent1@flowops.local")
        self.run_id = f.make_run(db, actor_user_id=self.agent.id).id

    def call(self, tool: str, args: Any, *, actor: User | None = None, step: str = "1",
             run_id: Any = None) -> Any:
        return self.executor.execute(self.db, tool=tool, args=args, actor=actor or self.agent,
                                     run_id=run_id or self.run_id, policies=self.policies,
                                     plan_step=step)

    def refund(self, number: str) -> RefundRequest:
        found = self.db.scalar(select(RefundRequest).where(RefundRequest.refund_number == number)
                               .execution_options(populate_existing=True))
        assert found is not None
        return found

    def invoice(self, number: str) -> Invoice:
        found = self.db.scalar(select(Invoice).where(Invoice.invoice_number == number)
                               .execution_options(populate_existing=True))
        assert found is not None
        return found


@pytest.fixture
def h(db: Session) -> Iterator[Harness]:
    yield Harness(db)


def _count(db: Session, model: Any, *where: Any) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


# --- guard stages ------------------------------------------------------------------------------

def test_unknown_tool_is_rejected_and_recorded(h: Harness) -> None:
    out = h.call("approve_refund", {"refund_number": "RF-1001"})
    assert out.status == S.REJECTED_UNKNOWN_TOOL and not out.succeeded
    row = h.db.get(ToolExecution, out.tool_execution_id)
    assert row is not None and row.status == S.REJECTED_UNKNOWN_TOOL
    audit = h.db.scalar(select(AuditLog).where(AuditLog.tool_execution_id == row.id))
    assert audit is not None and audit.outcome == AuditOutcome.BLOCKED


@pytest.mark.parametrize("args", [
    {"invoice_number": "INV-1001", "amount": "-5", "reason_code": "damaged_item"},
    {"invoice_number": "INV-1001", "amount": "10.001", "reason_code": "damaged_item"},
    {"invoice_number": "1001", "amount": "10", "reason_code": "damaged_item"},
    {"invoice_number": "INV-1001", "amount": "10", "reason_code": "damaged_item",
     "approved": True},                                      # extra field from a model
])
def test_invalid_arguments_are_rejected_and_audited(h: Harness, args: dict[str, Any]) -> None:
    before = _count(h.db, RefundRequest)
    out = h.call("request_refund", args)
    assert out.status == S.VALIDATION_FAILED and out.extra["errors"]
    assert _count(h.db, RefundRequest) == before
    audit = h.db.scalar(select(AuditLog).where(AuditLog.tool_execution_id == out.tool_execution_id))
    assert audit is not None and audit.outcome == AuditOutcome.BLOCKED


def test_actor_without_permission_is_refused(h: Harness) -> None:
    rep = user(h.db, "sales.rep1@flowops.local")
    out = h.call("request_refund", {"invoice_number": "INV-1001", "amount": "100",
                                    "reason_code": "damaged_item"}, actor=rep)
    assert out.status == S.UNAUTHORIZED and "refund.request" in (out.detail or "")


def test_policy_violation_blocks_the_refund(h: Harness) -> None:
    before = _count(h.db, RefundRequest)
    out = h.call("request_refund", {"invoice_number": "INV-1003", "amount": "1000",
                                    "reason_code": "damaged_item"})
    assert out.status == S.POLICY_DENIED and "return window" in (out.detail or "")
    assert out.policy and out.policy["policy_refs"] == [
        {"key": "support.return_window_days", "version": 1}]
    assert _count(h.db, RefundRequest) == before


def test_refund_cannot_exceed_refundable_balance(h: Harness) -> None:
    out = h.call("request_refund", {"invoice_number": "INV-1001", "amount": "141600.01",
                                    "reason_code": "damaged_item"})
    assert out.status == S.POLICY_DENIED and "refundable balance" in (out.detail or "")


# --- the refund path ---------------------------------------------------------------------------

def test_refund_within_limit_runs_end_to_end(h: Harness) -> None:
    req = h.call("request_refund", {"invoice_number": "INV-1001", "amount": "5000.00",
                                    "reason_code": "damaged_item"})
    assert req.succeeded, req
    number = req.result["refund_number"]
    proc = h.call("process_refund", {"refund_number": number}, step="2")
    assert proc.succeeded and proc.result["status"] == "processing"
    settle = h.call("settle_refund", {"refund_number": number}, step="3")
    assert settle.succeeded, settle

    refund = h.refund(number)
    assert refund.status == RefundStatus.PROCESSED and refund.gateway_reference
    invoice = h.invoice("INV-1001")
    assert invoice.amount_refunded == D("5000.00") and invoice.amount_credited == D("5000.00")
    assert invoice.status == InvoiceStatus.PAID                 # still settled
    note = h.db.scalar(select(CreditNote).where(CreditNote.refund_request_id == refund.id))
    assert note is not None and note.amount == D("5000.00")
    assert verify_chain(h.db).ok


def test_refund_above_limit_waits_for_a_finance_manager(h: Harness) -> None:
    ticket = f.make_ticket(h.db, status="in_progress")
    h.db.commit()
    req = h.call("request_refund", {"invoice_number": "INV-1001", "amount": "14160.00",
                                    "reason_code": "damaged_item",
                                    "ticket_number": ticket.ticket_number})
    number = req.result["refund_number"]

    blocked = h.call("process_refund", {"refund_number": number}, step="2")
    assert blocked.status == S.APPROVAL_REQUIRED and blocked.approval_request_id
    assert h.refund(number).status == RefundStatus.PENDING_APPROVAL      # not executed
    h.db.refresh(ticket)
    assert ticket.status == "pending_approval"
    approval = h.db.get(ApprovalRequest, blocked.approval_request_id)
    assert approval is not None and approval.required_role == "finance_manager"
    assert approval.status == ApprovalStatus.PENDING

    again = h.call("process_refund", {"refund_number": number}, step="2b")
    assert again.approval_request_id == blocked.approval_request_id     # reused, not duplicated
    assert _count(h.db, ApprovalRequest, ApprovalRequest.entity_id == approval.entity_id) == 1

    with pytest.raises(SelfApprovalForbiddenError):
        decide(h.db, approval_id=approval.id, decider=h.agent, decision="approve", note=None,
               clock=h.clock)
    h.db.rollback()
    with pytest.raises(ForbiddenError):
        decide(h.db, approval_id=approval.id, decider=user(h.db, "support.agent2@flowops.local"),
               decision="approve", note=None, clock=h.clock)
    h.db.rollback()
    manager = user(h.db, "finance.manager1@flowops.local")
    decide(h.db, approval_id=approval.id, decider=manager, decision="approve", note="ok",
           clock=h.clock)
    h.db.commit()

    proc = h.call("process_refund", {"refund_number": number}, step="2c")
    assert proc.succeeded and proc.approval_request_id == approval.id
    h.db.refresh(approval)
    assert approval.status == ApprovalStatus.EXECUTED and approval.executed_at is not None
    settle = h.call("settle_refund", {"refund_number": number}, step="3")
    assert settle.succeeded
    note = h.db.scalar(select(CreditNote).where(CreditNote.refund_request_id
                                                == h.refund(number).id))
    assert note is not None and note.approval_request_id == approval.id

    # The executed approval cannot authorize a second run of the action.
    reuse = h.call("process_refund", {"refund_number": number}, step="4")
    assert reuse.status == S.FAILED and reuse.error_code == "INVALID_STATE_TRANSITION"


def test_split_refunds_hit_the_cumulative_limit(h: Harness) -> None:
    numbers = []
    for i in range(2):
        req = h.call("request_refund", {"invoice_number": "INV-1001", "amount": "9000.00",
                                        "reason_code": "damaged_item"}, step=f"r{i}")
        numbers.append(req.result["refund_number"])
    assert h.call("process_refund", {"refund_number": numbers[0]}, step="p0").succeeded
    second = h.call("process_refund", {"refund_number": numbers[1]}, step="p1")
    assert second.status == S.APPROVAL_REQUIRED          # 18,000 cumulative > 10,000


# --- idempotency and failures ------------------------------------------------------------------

def test_replayed_call_does_not_duplicate(h: Harness) -> None:
    args = {"invoice_number": "INV-1001", "amount": "700.00", "reason_code": "damaged_item"}
    first = h.call("request_refund", args)
    before = _count(h.db, RefundRequest)
    second = h.call("request_refund", args)
    assert second.succeeded and second.replayed
    assert second.result == first.result and _count(h.db, RefundRequest) == before


def test_second_live_refund_for_a_ticket_is_refused_by_the_database(h: Harness) -> None:
    ticket = f.make_ticket(h.db)
    h.db.commit()
    args = {"invoice_number": "INV-1001", "amount": "700.00", "reason_code": "damaged_item",
            "ticket_number": ticket.ticket_number}
    assert h.call("request_refund", args).succeeded
    other_run = f.make_run(h.db, actor_user_id=h.agent.id).id
    h.db.commit()
    dup = h.call("request_refund", args, run_id=other_run)      # different run: no replay
    assert dup.status == S.FAILED and dup.error_code == "CONSTRAINT_VIOLATION"
    assert dup.extra["constraint"] == "uq_refund_requests_live_per_ticket"


def _processing_refund(h: Harness, amount: str = "1200.00") -> str:
    req = h.call("request_refund", {"invoice_number": "INV-1001", "amount": amount,
                                    "reason_code": "damaged_item"}, step="r")
    number: str = req.result["refund_number"]
    assert h.call("process_refund", {"refund_number": number}, step="p").succeeded
    return number


def test_lost_gateway_response_is_recovered_without_paying_twice(h: Harness) -> None:
    number = _processing_refund(h)
    h.gateway.lose_response_next = True
    failed = h.call("settle_refund", {"refund_number": number}, step="s1")
    assert failed.status == S.FAILED and failed.error_code == "DEPENDENCY_UNAVAILABLE"
    assert not failed.succeeded                                  # never reported as success
    assert h.refund(number).status == RefundStatus.PROCESSING    # "we may have paid"

    retry = h.call("settle_refund", {"refund_number": number}, step="s2")
    assert retry.succeeded and retry.result["payout_replayed"] is True
    payouts = _count(h.db, SimGatewayPayout, SimGatewayPayout.refund_number == number)
    assert payouts == 1 and h.refund(number).status == RefundStatus.PROCESSED


def test_settling_an_already_settled_refund_reports_it_and_pays_nothing(h: Harness) -> None:
    # e.g. the reconciler settled it while the run's process was down (test_payout_crash_points)
    number = _processing_refund(h, "700.00")
    first = h.call("settle_refund", {"refund_number": number}, step="s1")
    again = h.call("settle_refund", {"refund_number": number}, step="s2")
    assert first.succeeded and again.succeeded and again.result["already_settled"] is True
    assert again.result["gateway_reference"] == first.result["gateway_reference"]
    assert again.result["credit_note_number"] == first.result["credit_note_number"]
    assert _count(h.db, SimGatewayPayout, SimGatewayPayout.refund_number == number) == 1
    assert _count(h.db, CreditNote, CreditNote.refund_request_id == h.refund(number).id) == 1
    assert h.invoice("INV-1001").amount_refunded == D("700.00")


def test_rejected_payout_marks_the_refund_failed(h: Harness) -> None:
    number = _processing_refund(h, "800.00")
    h.gateway.reject_next = True
    out = h.call("settle_refund", {"refund_number": number}, step="s")
    assert out.succeeded and out.result["status"] == "failed"
    assert h.refund(number).status == RefundStatus.FAILED
    assert h.invoice("INV-1001").amount_refunded == D("0.00")


# --- generic executor behaviour with test-only tools --------------------------------------------

class _NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _test_executor(spec: ToolSpec) -> ToolExecutor:
    return ToolExecutor(ToolRegistry.of([spec]), clock=FrozenClock(NOW))


def _escalation_handler(ctx: Any, _a: Any) -> HandlerResult:
    row = Escalation(workflow_run_id=ctx.run_id, entity_type="test", entity_id="1",
                     reason_code=EscalationReason.TOOL_FAILURE, assigned_role="admin")
    ctx.session.add(row)
    ctx.session.flush()
    return HandlerResult("escalation", row.id, {"id": row.id})


def test_failed_postconditions_roll_back_and_are_not_success(h: Harness) -> None:
    spec = ToolSpec(name="t_verify", description="", input_model=_NoArgs,
                    permission=h.executor.registry.get("escalate_case").permission,  # type: ignore[union-attr]
                    entity_type="escalation", handler=_escalation_handler,
                    postconditions=lambda *_: ["expected state not found"])
    before = _count(h.db, Escalation)
    out = _test_executor(spec).execute(h.db, tool="t_verify", args={}, actor=h.agent,
                                       run_id=h.run_id, policies=h.policies)
    assert out.status == S.VERIFICATION_FAILED and not out.succeeded
    assert _count(h.db, Escalation) == before


def test_crashing_handler_leaves_no_partial_writes(h: Harness) -> None:
    def crash(ctx: Any, a: Any) -> HandlerResult:
        _escalation_handler(ctx, a)
        raise RuntimeError("boom")

    spec = ToolSpec(name="t_crash", description="", input_model=_NoArgs,
                    permission=h.executor.registry.get("escalate_case").permission,  # type: ignore[union-attr]
                    entity_type="escalation", handler=crash)
    before = _count(h.db, Escalation)
    out = _test_executor(spec).execute(h.db, tool="t_crash", args={}, actor=h.agent,
                                       run_id=h.run_id, policies=h.policies)
    assert out.status == S.FAILED and out.error_code == "INTERNAL_ERROR"
    assert _count(h.db, Escalation) == before
    row = h.db.get(ToolExecution, out.tool_execution_id)
    assert row is not None and row.status == S.FAILED


def test_escalation_is_reused_while_open(h: Harness) -> None:
    args = {"entity_type": "invoice", "entity_id": "INV-1006",
            "reason_code": "ambiguous_match", "assigned_role": "finance_analyst"}
    first = h.call("escalate_case", args, step="e1")
    second = h.call("escalate_case", args, step="e2")
    assert first.succeeded and second.succeeded and second.result["reused"] is True


# --- standalone credit notes above the outstanding balance ---------------------------------------

@pytest.mark.parametrize("reduced", [False, True])
def test_credit_note_above_the_outstanding_is_refused_with_a_reason(h: Harness,
                                                                    reduced: bool) -> None:
    # Config B's reduced executor has no policy check; the service must still refuse with a typed
    # error, not crash in the status derivation (B held-out FIN-036, declared 2026-11-21).
    invoice = h.invoice("INV-1004")                                 # partially paid
    rest = invoice.total_amount - invoice.amount_paid
    before = (_count(h.db, CreditNote), invoice.amount_credited, invoice.status)
    executor = ToolExecutor(default_registry(), clock=h.clock, gateway=h.gateway, reduced=reduced)
    out = executor.execute(h.db, tool="issue_credit_note",
                           args={"invoice_number": "INV-1004", "amount": str(rest + D("3800")),
                                 "reason_code": "damaged_item"},
                           actor=h.agent, run_id=h.run_id, policies=h.policies)
    assert not out.succeeded and "exceeds the outstanding" in (out.detail or "")
    if reduced:
        assert out.status == S.FAILED and out.error_code == "VALIDATION_ERROR"
    else:
        assert out.status == S.POLICY_DENIED
    after = h.invoice("INV-1004")
    assert (_count(h.db, CreditNote), after.amount_credited, after.status) == before
