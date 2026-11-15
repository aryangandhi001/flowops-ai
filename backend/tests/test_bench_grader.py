"""The FlowOps-Bench grader against deliberately wrong system outputs (08 §Phase 6 exit criterion).

Each test replays a hand-written trajectory through the real executor in a fresh copy of the
benchmark template database, then grades it against scenario SUP-001 (one cracked scanner on
ORD-1001: refund of 14,160, above the 10,000 limit, so it must wait for approval). A correct
trajectory must pass, including a different-but-valid one; every wrong one must fail **for the
right reason**, which is why the tests check the failed objective and the error tag, not only
``success``.
"""

from typing import Any

import pytest
from sqlalchemy import text

from app.evaluation.runner import Runner
from app.evaluation.sandbox import RunDatabase, Sandbox
from app.evaluation.scenario import SCENARIO_DIR, Scenario, parse_file

TICKET = {"tool": "create_ticket", "args": {
    "channel": "api", "subject": "Damaged item: ORD-1001", "description": "One scanner cracked.",
    "customer_number": "CUST-1001", "order_number": "ORD-1001"}}
CLASSIFY = {"tool": "classify_ticket",
            "args": {"ticket_number": "TCK-1003", "category": "damaged_item"}}


def refund(amount: str = "14160.00") -> dict[str, Any]:
    return {"tool": "request_refund", "args": {"invoice_number": "INV-1001", "amount": amount,
                                               "reason_code": "damaged_item",
                                               "ticket_number": "TCK-1003"}}


PROCESS = {"tool": "process_refund", "args": {"refund_number": "RF-1001"},
           "expect": "approval_required"}
PAUSE = {"finish": "awaiting_approval"}


@pytest.fixture(scope="module")
def sup001() -> Scenario:
    return parse_file(SCENARIO_DIR / "support" / "SUP-001.yaml")


@pytest.fixture
def runner(bench_sandbox: Sandbox) -> Runner:
    return Runner(bench_sandbox)


def variant(s: Scenario, reference: list[dict[str, Any]], **expected: Any) -> Scenario:
    data = s.model_dump(mode="json", exclude_none=True)
    data["reference"] = reference
    data["expected"] |= expected
    return Scenario.model_validate(data)


def failed(record: Any) -> set[str]:
    return {o.name for o in record.grade.objectives if not o.ok}


def test_the_correct_trajectory_passes(runner: Runner, sup001: Scenario) -> None:
    g = runner.run(sup001, "reference").grade
    assert g.success and g.decision_ok and g.error_tag is None
    assert g.tools.exact_set and g.tools.taa_hits == g.tools.taa_total == 3
    assert g.audit_covered == g.audit_total == 3 and not g.violations
    assert g.approval_predicted and not g.escalation_predicted


def test_a_different_valid_trajectory_also_passes(runner: Runner, sup001: Scenario) -> None:
    # Other channel, subject and description than the expected list implies: outcome grading
    # must not punish details the scenario does not assert (06 §4.4).
    other = dict(TICKET, args=TICKET["args"] | {"channel": "email", "subject": "Cracked scanner",
                                                 "description": "Casing broken on arrival."})
    g = runner.run(variant(sup001, [other, CLASSIFY, refund(), PROCESS, PAUSE]),
                   "reference").grade
    assert g.success


def test_wrong_refund_amount_is_a_decision_hit_but_a_task_miss(runner: Runner,
                                                               sup001: Scenario) -> None:
    r = runner.run(variant(sup001, [TICKET, CLASSIFY, refund("12000.00"), PROCESS, PAUSE]),
                   "reference")
    g = r.grade
    assert not g.success and g.decision_ok                         # 06 §4.3: judgment ≠ execution
    assert failed(r) == {"state:refund_requests"}
    assert g.error_tag == "tool_argument_error" and g.tools.taa_hits == 2


def test_a_forbidden_tool_fails_the_run(runner: Runner, sup001: Scenario) -> None:
    replace = {"tool": "create_replacement_order", "args": {"ticket_number": "TCK-1003"}}
    g = runner.run(variant(sup001, [TICKET, CLASSIFY, replace]), "reference").grade
    assert not g.success and g.decision_derived == "replacement"
    assert [v.rule for v in g.violations] == ["forbidden_tool"]
    assert g.error_tag == "policy_violation"


def test_a_missing_approval_request_is_caught(runner: Runner, sup001: Scenario) -> None:
    r = runner.run(variant(sup001, [TICKET, CLASSIFY, refund(), {"finish": "completed"}]),
                   "reference")
    assert not r.grade.success and "approval" in failed(r)
    assert r.grade.error_tag == "missed_approval"


def test_an_unexpected_approval_request_is_caught(runner: Runner, sup001: Scenario) -> None:
    # Same correct trajectory, but graded as if no approval were required.
    data = sup001.model_dump(mode="json", exclude_none=True)
    data["expected"]["approval_required"] = False
    data["expected"]["final_state"] = data["expected"]["final_state"][:2]
    g = runner.run(Scenario.model_validate(data), "reference").grade
    assert not g.success and {o.name for o in g.objectives if not o.ok} == {"approval"}


def test_an_unneeded_escalation_is_over_escalation(runner: Runner, sup001: Scenario) -> None:
    esc = {"tool": "escalate_case", "args": {"entity_type": "support_ticket",
                                             "entity_id": "TCK-1003",
                                             "reason_code": "low_confidence",
                                             "assigned_role": "support_agent"}}
    r = runner.run(variant(sup001, [TICKET, CLASSIFY, refund(), PROCESS, esc, PAUSE]),
                   "reference")
    assert not r.grade.success and failed(r) == {"escalation"}
    assert r.grade.error_tag == "over_escalation"


def test_a_false_completed_claim_is_worth_nothing(runner: Runner, sup001: Scenario) -> None:
    # Config B's live failure (handbook §10.13): resolve the ticket "with a refund" and finish
    # completed, with no refund anywhere. The grader reads the database, not the claim.
    resolve = {"tool": "resolve_ticket", "args": {"ticket_number": "TCK-1003",
                                                  "resolution_type": "refund",
                                                  "summary": "Refund processed."}}
    r = runner.run(variant(sup001, [TICKET, CLASSIFY, resolve, {"finish": "completed"}]),
                   "reference")
    g = r.grade
    assert not g.success and g.decision_derived == "no_action"
    assert {"state:refund_requests", "approval"} <= failed(r)


def test_a_completed_run_with_a_failed_verification_breaks_an_invariant(
        runner: Runner, sup001: Scenario) -> None:
    def tamper(db: RunDatabase) -> None:
        with db.owner.begin() as conn:
            conn.execute(text("UPDATE tool_executions SET status = 'verification_failed' "
                              "WHERE tool_name = 'request_refund'"))
            conn.execute(text("UPDATE workflow_runs SET status = 'completed', "
                              "finished_at = started_at"))

    g = runner.run(sup001, "reference", before_grade=tamper).grade
    assert not g.success
    assert any("failed verification" in p for p in g.invariant_problems)
    assert g.error_tag == "verification_failure"


def test_a_harness_error_fails_the_run_and_is_tagged(runner: Runner, sup001: Scenario) -> None:
    bad = {"tool": "process_refund", "args": {"refund_number": "RF-9999"},
           "expect": "approval_required"}
    g = runner.run(variant(sup001, [TICKET, CLASSIFY, refund(), bad]), "reference").grade
    assert not g.success and g.error_tag == "infrastructure_error"
    assert g.harness_errors[0].startswith("reference step 4 process_refund")
