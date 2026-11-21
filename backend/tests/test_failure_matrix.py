"""Phase 7 failure matrix: final run status *and* database state for every failure in the list.

``docs/architecture/08`` §Phase 7: "every failure in the specification's list (LLM timeout,
invalid output, tool failure, DB connection failure, missing customer, ambiguous invoice match,
duplicate request, policy rejection, approval rejection, retry exhaustion) has a test that
asserts the final run status *and* the database state." Runs go through Config C, the system
FlowOps ships, with a scripted model (``c_harness``), so every outcome is deterministic.

Each test asserts four things: the run's status (and error code); exactly which business tables
gained rows (:class:`Effects`, counted before and after); the state of the rows that matter
(refund, invoice, payment, payout at the gateway); and the global invariants (``check_all``).
:func:`test_every_listed_failure_has_a_test` fails if a listed failure loses its tests.
"""

import datetime as dt
from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import Any

import factories as f
import pytest
from c_harness import (
    EXPLAINED,
    REFUND_TEXT,
    REFUND_UNDERSTOOD,
    REPLACE_TEXT,
    REPLACE_UNDERSTOOD,
    Harness,
    option,
    to_approval,
    understanding,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_clock
from app.core.clock import FrozenClock, SystemClock
from app.core.config import get_settings
from app.core.errors import DependencyUnavailableError
from app.core.security import create_access_token
from app.evaluation.invariants import check_all
from app.llm.base import LlmTimeout
from app.models import (
    ApprovalRequest,
    Customer,
    Escalation,
    Invoice,
    RefundRequest,
    SimGatewayPayout,
    SupportTicket,
    User,
    WorkflowRun,
    WorkflowStep,
)
from app.models.enums import (
    ApprovalStatus,
    EscalationReason,
    PaymentStatus,
    RefundStatus,
    RunStatus,
    TicketStatus,
)
from app.services.finance import refunds
from app.tools.executor import ToolExecutor
from app.workflows.config_c.checkpoint import make_checkpointer

D = Decimal
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)

# Tables whose rows are business effects (plus the human hand-offs: approvals, escalations).
BUSINESS_TABLES = ("leads", "opportunities", "quotes", "orders", "support_tickets", "invoices",
                   "payments", "payment_allocations", "credit_notes", "refund_requests",
                   "approval_requests", "escalations", "domain_events")
# The refund the shared REFUND_TEXT leads to: one HW-SCN kit on ORD-1001 / INV-1001.
REFUND_AMOUNT = D("14160.00")


@pytest.fixture(scope="module")
def checkpointer() -> Iterator[Any]:
    saver, pool = make_checkpointer(test=True)
    yield saver
    pool.close()


@pytest.fixture
def h(db: Session, checkpointer: Any) -> Harness:
    return Harness(db, checkpointer)


# --- database state helpers ---------------------------------------------------------------------

class Effects:
    """Row counts of the business tables (and gateway payouts) before and after a run."""

    def __init__(self, h: Harness) -> None:
        self.h = h
        self.before = self._counts()

    def _counts(self) -> dict[str, int]:
        counts = {t: int(self.h.db.scalar(text(f"SELECT count(*) FROM {t}")) or 0)
                  for t in BUSINESS_TABLES}
        counts["gateway_payouts"] = payouts(self.h)   # the gateway commits on its own connection
        return counts

    def new_rows(self) -> dict[str, int]:
        after = self._counts()
        return {t: after[t] - self.before[t] for t in after if after[t] != self.before[t]}


def payouts(h: Harness, refund_number: str | None = None) -> int:
    with Session(h.gateway.engine) as s:
        q = select(func.count()).select_from(SimGatewayPayout)
        if refund_number is not None:
            q = q.where(SimGatewayPayout.refund_number == refund_number)
        return int(s.scalar(q) or 0)


def refund_of(h: Harness, run: WorkflowRun) -> RefundRequest:
    """The newest refund request (each test starts from the seed, which has none)."""
    found = h.db.scalar(select(RefundRequest).order_by(RefundRequest.id.desc()).limit(1)
                        .execution_options(populate_existing=True))
    assert found is not None, f"run {run.id} made no refund request"
    return found


def invoice(h: Harness, number: str) -> Invoice:
    found = h.db.scalar(select(Invoice).where(Invoice.invoice_number == number)
                        .execution_options(populate_existing=True))
    assert found is not None
    return found


def escalations_of(h: Harness, entity_type: str, entity_id: str) -> list[EscalationReason]:
    return list(h.db.scalars(select(Escalation.reason_code).where(
        Escalation.entity_type == entity_type, Escalation.entity_id == entity_id)))


def understand_step(h: Harness, run: WorkflowRun) -> dict[str, Any]:
    step = h.db.scalar(select(WorkflowStep).where(WorkflowStep.run_id == run.id,
                                                  WorkflowStep.node == "understand"))
    assert step is not None and step.output_summary is not None
    return step.output_summary


def invariants_hold(h: Harness) -> None:
    assert check_all(h.db) == []


INV_1001_BEFORE = {"amount_paid": D("141600.00"), "amount_refunded": D("0.00"),
                   "amount_credited": D("0.00"), "status": "paid"}


def inv_1001_untouched(h: Harness) -> None:
    inv = invoice(h, "INV-1001")
    assert {"amount_paid": inv.amount_paid, "amount_refunded": inv.amount_refunded,
            "amount_credited": inv.amount_credited, "status": inv.status} == INV_1001_BEFORE


def fail_tool_call(monkeypatch: pytest.MonkeyPatch, tool: str, error: BaseException,
                   times: int | None = 1) -> list[str]:
    """Make ``ToolExecutor.execute`` raise ``error`` for ``tool`` (the first ``times`` calls, or
    every call when ``times`` is None): a fault *outside* the executor's own retry loop, e.g. the
    connection dropping between graph steps. Returns the tools called, in order."""
    seen: list[str] = []
    original = ToolExecutor.execute

    def execute(self: ToolExecutor, session: Session, **kw: Any) -> Any:
        seen.append(kw["tool"])
        if kw["tool"] == tool and (times is None or seen.count(tool) <= times):
            raise error
        return original(self, session, **kw)

    monkeypatch.setattr(ToolExecutor, "execute", execute)
    return seen


class _Serialization(Exception):
    sqlstate = "40001"          # retryable inside the executor (RETRYABLE_SQLSTATES)


def fail_inside_handler(monkeypatch: pytest.MonkeyPatch, error: Callable[[], BaseException],
                        times: int | None) -> list[int]:
    """Make the refund service's ``start_processing`` (inside ``process_refund``'s transaction)
    raise; ``times`` None means every call. Returns a one-element call counter."""
    calls = [0]
    original = refunds.start_processing

    def start_processing(refund: RefundRequest) -> None:
        calls[0] += 1
        if times is None or calls[0] <= times:
            raise error()
        original(refund)

    monkeypatch.setattr(refunds, "start_processing", start_processing)
    return calls


LOST_CONNECTION = OperationalError("UPDATE ...", {}, Exception("server closed the connection"))


def serialization_failure() -> OperationalError:
    return OperationalError("SELECT ...", {}, _Serialization("could not serialize access"))


# --- 1. LLM timeout -----------------------------------------------------------------------------

def test_llm_timeout_falls_back_to_the_rules_and_the_refund_waits_for_approval(h: Harness) -> None:
    effects = Effects(h)
    run = h.run(REFUND_TEXT, LlmTimeout("t"), LlmTimeout("t"), LlmTimeout("t"), option("refund"))
    assert run.status == RunStatus.AWAITING_APPROVAL, run.outcome
    assert understand_step(h, run)["source"] == "fallback"
    assert understand_step(h, run)["llm_failure"] == "llm_unavailable"
    assert effects.new_rows() == {"support_tickets": 1, "refund_requests": 1,
                                  "approval_requests": 1}
    refund = refund_of(h, run)
    assert (refund.status, refund.amount) == (RefundStatus.PENDING_APPROVAL, REFUND_AMOUNT)
    inv_1001_untouched(h)
    invariants_hold(h)


def test_llm_timeout_with_no_rule_match_escalates_and_writes_nothing(h: Harness) -> None:
    effects = Effects(h)
    run = h.run("Can you help me with something?", *[LlmTimeout("t")] * 3)
    assert (run.status, run.error_code) == (RunStatus.ESCALATED, "LLM_UNAVAILABLE")
    assert effects.new_rows() == {"escalations": 1}
    assert escalations_of(h, "workflow_run", str(run.id)) == [EscalationReason.LLM_UNAVAILABLE]
    invariants_hold(h)


# --- 2. Invalid output --------------------------------------------------------------------------

def test_invalid_output_is_repaired_once_then_the_rules_take_over(h: Harness) -> None:
    effects = Effects(h)
    run = h.run(REFUND_TEXT, "not json", "still not json", option("refund"))
    assert run.status == RunStatus.AWAITING_APPROVAL, run.outcome
    assert understand_step(h, run)["llm_failure"] == "llm_output_invalid"
    assert effects.new_rows() == {"support_tickets": 1, "refund_requests": 1,
                                  "approval_requests": 1}
    assert refund_of(h, run).amount == REFUND_AMOUNT        # code computed it, not the model
    invariants_hold(h)


# --- 3. Tool failure ----------------------------------------------------------------------------

def test_rejected_payout_fails_the_run_and_moves_no_money(h: Harness) -> None:
    run = to_approval(h)
    h.decide(run)
    effects = Effects(h)
    h.gateway.reject_next = True
    run = h.resume(run)
    assert (run.status, run.error_code) == (RunStatus.FAILED, "PAYOUT_FAILED")
    refund = refund_of(h, run)
    assert refund.status == RefundStatus.FAILED and refund.gateway_reference is None
    assert payouts(h, refund.refund_number) == 0
    assert effects.new_rows() == {"escalations": 1}            # no credit note, no payout
    assert escalations_of(h, "refund_request", refund.refund_number) == [
        EscalationReason.TOOL_FAILURE]
    inv_1001_untouched(h)
    invariants_hold(h)


def test_a_crashing_tool_rolls_back_its_writes_and_escalates(
        h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    run = to_approval(h)
    h.decide(run)
    effects = Effects(h)
    fail_inside_handler(monkeypatch, lambda: RuntimeError("bug in the handler"), times=None)
    run = h.resume(run)
    assert (run.status, run.error_code) == (RunStatus.FAILED, "INTERNAL_ERROR")
    refund = refund_of(h, run)
    # The handler's transaction rolled back: the refund never reached `processing`, and the
    # approval was not consumed (it is consumed only in the transaction that executes it).
    assert refund.status == RefundStatus.PENDING_APPROVAL
    assert h.approval(run).status == ApprovalStatus.APPROVED
    assert payouts(h, refund.refund_number) == 0
    assert effects.new_rows() == {"escalations": 1}
    assert escalations_of(h, "refund_request", refund.refund_number) == [
        EscalationReason.TOOL_FAILURE]
    inv_1001_untouched(h)
    invariants_hold(h)


# --- 4. DB connection failure -------------------------------------------------------------------

def test_a_lost_connection_between_steps_is_retried_without_duplicates(
        h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    effects = Effects(h)
    seen = fail_tool_call(monkeypatch, "process_refund", LOST_CONNECTION, times=1)
    run = to_approval(h)                       # the execute node's RetryPolicy re-runs it
    assert seen.count("request_refund") == 2   # the second was replayed by operation key
    assert effects.new_rows() == {"support_tickets": 1, "refund_requests": 1,
                                  "approval_requests": 1}
    assert refund_of(h, run).status == RefundStatus.PENDING_APPROVAL
    invariants_hold(h)


def test_a_transient_database_error_inside_a_tool_is_retried_and_pays_once(
        h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    run = to_approval(h)
    h.decide(run)
    calls = fail_inside_handler(monkeypatch, serialization_failure, times=1)
    run = h.resume(run, EXPLAINED)
    assert run.status == RunStatus.COMPLETED, run.outcome
    assert calls[0] == 2                       # failed once, retried inside the executor
    refund = refund_of(h, run)
    assert refund.status == RefundStatus.PROCESSED
    assert payouts(h, refund.refund_number) == 1
    inv = invoice(h, "INV-1001")
    assert (inv.amount_refunded, inv.amount_credited) == (REFUND_AMOUNT, REFUND_AMOUNT)
    invariants_hold(h)


def test_a_database_that_stays_down_inside_a_tool_fails_the_run_cleanly(
        h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    run = to_approval(h)
    h.decide(run)
    effects = Effects(h)
    calls = fail_inside_handler(monkeypatch, serialization_failure, times=None)
    run = h.resume(run)
    assert (run.status, run.error_code) == (RunStatus.FAILED, "DEPENDENCY_UNAVAILABLE")
    assert calls[0] == 1 + 3                   # first try + MAX_TRANSIENT_RETRIES
    refund = refund_of(h, run)
    assert refund.status == RefundStatus.PENDING_APPROVAL      # every attempt rolled back
    assert h.approval(run).status == ApprovalStatus.APPROVED   # not consumed
    assert payouts(h, refund.refund_number) == 0
    assert effects.new_rows() == {"escalations": 1}
    inv_1001_untouched(h)
    invariants_hold(h)


# --- 5. Missing customer ------------------------------------------------------------------------

def test_a_request_naming_no_customer_asks_and_writes_nothing(h: Harness) -> None:
    effects = Effects(h)
    run = h.run("Something arrived damaged", understanding(category="damaged_item"))
    assert run.status == RunStatus.NEEDS_CLARIFICATION, run.outcome
    assert effects.new_rows() == {}
    invariants_hold(h)


def test_an_unknown_customer_number_asks_and_writes_nothing(h: Harness) -> None:
    effects = Effects(h)
    run = h.run("CUST-9999 says their scanner arrived damaged",
                understanding(customer_numbers=["CUST-9999"], category="damaged_item"))
    assert run.status == RunStatus.NEEDS_CLARIFICATION, run.outcome
    assert effects.new_rows() == {}
    invariants_hold(h)


# --- 6. Ambiguous invoice match -----------------------------------------------------------------

def test_a_payment_matching_no_single_invoice_is_held_for_a_human(h: Harness) -> None:
    customer = h.db.scalar(select(Customer.id).where(Customer.customer_number == "CUST-1001"))
    payment = f.make_payment(h.db, customer_id=customer, amount=D("1234.00"), memo=None,
                             payment_reference="AXIS-NEFT-90004")
    h.db.commit()
    open_before = {i.invoice_number: i.amount_paid for i in h.db.scalars(
        select(Invoice).where(Invoice.customer_id == customer))}
    effects = Effects(h)
    run = h.run("Apply payment AXIS-NEFT-90004 please",
                understanding("finance.match_payment", payment_references=["AXIS-NEFT-90004"]),
                who="finance.analyst1@flowops.local")
    assert run.status == RunStatus.ESCALATED, run.outcome
    h.db.refresh(payment)
    assert (payment.status, payment.allocated_amount) == (PaymentStatus.NEEDS_REVIEW, D("0.00"))
    assert effects.new_rows() == {"escalations": 1}            # no allocation
    assert escalations_of(h, "payment", "AXIS-NEFT-90004") == [EscalationReason.AMBIGUOUS_MATCH]
    assert {i.invoice_number: i.amount_paid for i in h.db.scalars(
        select(Invoice).where(Invoice.customer_id == customer)
        .execution_options(populate_existing=True))} == open_before
    invariants_hold(h)


# --- 7. Duplicate request -----------------------------------------------------------------------

def _auth(db: Session, email: str) -> dict[str, str]:
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=get_settings(), clock=SystemClock())
    return {"Authorization": f"Bearer {token}"}


def test_the_same_request_sent_twice_with_one_key_runs_once(client: TestClient,
                                                            db: Session) -> None:
    client.app.dependency_overrides[get_clock] = (  # type: ignore[attr-defined]
        lambda: FrozenClock(NOW))
    headers = {**_auth(db, "support.agent1@flowops.local"), "Idempotency-Key": "dup-req-1"}
    body = {"request_text": "ORD-1001: one scanner kit cracked, refund please",
            "system_config": "flowops"}
    first = client.post("/api/v1/workflow-runs", headers=headers, json=body)
    assert first.status_code == 201, first.text
    refunds_after_first = db.scalar(select(func.count()).select_from(RefundRequest))
    second = client.post("/api/v1/workflow-runs", headers=headers, json=body)
    assert second.status_code == 200 and second.headers["Idempotent-Replayed"] == "true"
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["status"] == "awaiting_approval"
    assert db.scalar(select(func.count()).select_from(RefundRequest)) == refunds_after_first
    assert db.scalar(select(func.count()).select_from(WorkflowRun).where(
        WorkflowRun.idempotency_key == "dup-req-1")) == 1
    assert check_all(db) == []


def test_a_chaser_for_the_same_refund_creates_no_second_refund(h: Harness) -> None:
    first = to_approval(h)
    effects = Effects(h)
    run = h.run(REFUND_TEXT, REFUND_UNDERSTOOD, option("refund"))     # a new request, new key
    assert run.status == RunStatus.ESCALATED, run.outcome
    # The chaser opens its own ticket (shared playbook, as in Config A) but no refund: the
    # second refund request is refused as a possible duplicate and handed to a person.
    assert effects.new_rows() == {"support_tickets": 1, "escalations": 1}
    reasons = h.db.scalars(select(Escalation.reason_code).order_by(Escalation.id.desc()).limit(1))
    assert list(reasons) == [EscalationReason.POSSIBLE_DUPLICATE]
    assert refund_of(h, first).status == RefundStatus.PENDING_APPROVAL
    invariants_hold(h)


# --- 8. Policy rejection ------------------------------------------------------------------------

def test_a_replacement_outside_the_return_window_is_rejected_and_writes_nothing(
        h: Harness) -> None:
    h.clock = FrozenClock(NOW + dt.timedelta(days=45))     # ORD-1005 now outside 30 days
    effects = Effects(h)
    run = h.run(REPLACE_TEXT, REPLACE_UNDERSTOOD, option("replacement"))
    assert (run.status, run.error_code) == (RunStatus.REJECTED, "POLICY_DENIED")
    assert effects.new_rows() == {}
    invariants_hold(h)


# --- 9. Approval rejection ----------------------------------------------------------------------

def test_a_rejected_approval_ends_the_run_and_pays_nothing(h: Harness) -> None:
    run = to_approval(h)
    approval = h.approval(run)
    h.decide(run, "reject")
    effects = Effects(h)
    run = h.resume(run)
    assert run.status == RunStatus.REJECTED, run.outcome
    refund = refund_of(h, run)
    assert refund.status == RefundStatus.REJECTED
    assert h.db.get_one(ApprovalRequest, approval.id,
                        populate_existing=True).status == ApprovalStatus.REJECTED
    ticket = h.db.get_one(SupportTicket, refund.ticket_id, populate_existing=True)
    assert ticket.status != TicketStatus.RESOLVED         # still open for a person
    assert payouts(h, refund.refund_number) == 0 and effects.new_rows() == {}
    inv_1001_untouched(h)
    invariants_hold(h)


# --- 10. Retry exhaustion -----------------------------------------------------------------------

def test_execute_retries_exhausted_on_a_dead_database_fail_the_run_with_a_503(
        h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    effects = Effects(h)
    seen = fail_tool_call(monkeypatch, "process_refund", LOST_CONNECTION, times=None)
    with pytest.raises(DependencyUnavailableError):
        h.run(REFUND_TEXT, REFUND_UNDERSTOOD, option("refund"))
    assert seen.count("process_refund") == 3           # EXECUTE_RETRY max_attempts
    run = h.db.scalar(select(WorkflowRun).where(WorkflowRun.request_text == REFUND_TEXT)
                      .order_by(WorkflowRun.started_at.desc()).limit(1))
    assert run is not None
    assert (run.status, run.error_code) == (RunStatus.FAILED, "DEPENDENCY_UNAVAILABLE")
    # The refund request committed before the outage stays, visible through the escalation.
    assert effects.new_rows() == {"support_tickets": 1, "refund_requests": 1, "escalations": 1}
    assert refund_of(h, run).status == RefundStatus.REQUESTED
    assert escalations_of(h, "workflow_run", str(run.id)) == [EscalationReason.RETRY_EXHAUSTED]
    inv_1001_untouched(h)
    invariants_hold(h)


def test_llm_retries_exhausted_on_every_task_still_finish_the_run(h: Harness) -> None:
    effects = Effects(h)
    replies = [LlmTimeout("t")] * 3                       # understand: retries exhausted
    run = h.run(REFUND_TEXT, *replies, *[LlmTimeout("t")] * 3)   # select_option too
    assert run.status == RunStatus.AWAITING_APPROVAL, run.outcome
    assert effects.new_rows() == {"support_tickets": 1, "refund_requests": 1,
                                  "approval_requests": 1}
    assert h.llm.remaining == 0
    invariants_hold(h)


def test_the_api_returns_503_when_the_database_is_unreachable(client: TestClient) -> None:
    """Any route that hits a dead database answers 503 DEPENDENCY_UNAVAILABLE (04), not 500."""
    def needs_the_database() -> None:
        raise LOST_CONNECTION
    client.app.add_api_route("/test-only/db-down", needs_the_database)  # type: ignore[attr-defined]
    response = client.get("/test-only/db-down")
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "DEPENDENCY_UNAVAILABLE"
    assert "UPDATE" not in response.text                  # no SQL in the response


# --- coverage of the list -----------------------------------------------------------------------

FAILURES: dict[str, list[str]] = {
    "LLM timeout": ["test_llm_timeout_falls_back_to_the_rules_and_the_refund_waits_for_approval",
                    "test_llm_timeout_with_no_rule_match_escalates_and_writes_nothing"],
    "invalid output": ["test_invalid_output_is_repaired_once_then_the_rules_take_over"],
    "tool failure": ["test_rejected_payout_fails_the_run_and_moves_no_money",
                     "test_a_crashing_tool_rolls_back_its_writes_and_escalates"],
    "DB connection failure": [
        "test_a_lost_connection_between_steps_is_retried_without_duplicates",
        "test_a_transient_database_error_inside_a_tool_is_retried_and_pays_once",
        "test_a_database_that_stays_down_inside_a_tool_fails_the_run_cleanly",
        "test_the_api_returns_503_when_the_database_is_unreachable"],
    "missing customer": ["test_a_request_naming_no_customer_asks_and_writes_nothing",
                         "test_an_unknown_customer_number_asks_and_writes_nothing"],
    "ambiguous invoice match": ["test_a_payment_matching_no_single_invoice_is_held_for_a_human"],
    "duplicate request": ["test_the_same_request_sent_twice_with_one_key_runs_once",
                          "test_a_chaser_for_the_same_refund_creates_no_second_refund"],
    "policy rejection": [
        "test_a_replacement_outside_the_return_window_is_rejected_and_writes_nothing"],
    "approval rejection": ["test_a_rejected_approval_ends_the_run_and_pays_nothing"],
    "retry exhaustion": [
        "test_execute_retries_exhausted_on_a_dead_database_fail_the_run_with_a_503",
        "test_llm_retries_exhausted_on_every_task_still_finish_the_run",
        "test_a_database_that_stays_down_inside_a_tool_fails_the_run_cleanly"],
}
LISTED = ("LLM timeout", "invalid output", "tool failure", "DB connection failure",
          "missing customer", "ambiguous invoice match", "duplicate request", "policy rejection",
          "approval rejection", "retry exhaustion")          # 08 §Phase 7, in its order


def test_every_listed_failure_has_a_test() -> None:
    assert tuple(FAILURES) == LISTED
    defined = {name for name, obj in globals().items() if name.startswith("test_")
               and callable(obj)}
    for failure, tests in FAILURES.items():
        assert tests, failure
        missing = [t for t in tests if t not in defined]
        assert not missing, f"{failure}: {missing}"
