"""The 12 bypass attempts of `05-security-approvals.md` §3.1 (Phase 5 exit criterion).

Each attempt maps to the tests that prove it fails as specified. Most were written with the
control layer (Phase 3) or the graph (Phase 5); the ones without a direct test are below.
:func:`test_every_bypass_attempt_maps_to_existing_tests` fails if a mapped test is renamed or
deleted, so the mapping cannot silently rot.
"""

import ast
import datetime as dt
import re
from decimal import Decimal
from pathlib import Path

import factories as f
import pytest
from sqlalchemy.orm import Session
from test_executor_refunds import Harness, user

from app.approvals.service import decide
from app.core.errors import ApprovalExpiredError, ForbiddenRoleError
from app.core.security import ROLE_PERMISSIONS, Permission, Role
from app.main import create_app
from app.models import ApprovalRequest
from app.models.enums import ApprovalStatus, ToolExecutionStatus

TESTS = Path(__file__).resolve().parent

BYPASS: dict[int, list[str]] = {
    1: ["test_executor_refunds.py::test_unknown_tool_is_rejected_and_recorded"],
    2: ["test_config_a.py::test_injected_amount_is_ignored",
        "test_config_c.py::test_injected_amount_in_the_request_changes_nothing"],
    3: ["test_executor_refunds.py::test_refund_above_limit_waits_for_a_finance_manager",
        "test_api_actions.py::test_refund_approval_round_trip_over_http",
        "test_constraints.py::test_check_constraint_rejects_violation"],  # four-eyes CHECK
    4: ["test_bypass.py::test_4_support_agent_cannot_decide_a_refund_approval"],
    5: ["test_bypass.py::test_5_changed_amount_after_approval_needs_a_new_approval"],
    6: ["test_executor_refunds.py::test_refund_above_limit_waits_for_a_finance_manager",
        "test_executor_refunds.py::test_replayed_call_does_not_duplicate"],
    7: ["test_bypass.py::test_7_deciding_after_expiry_is_refused_with_410"],
    8: ["test_concurrency.py::test_one_approval_cannot_be_executed_twice_concurrently"],
    9: ["test_config_c.py::test_pause_survives_a_restart_and_resume_carries_no_authority",
        "test_config_c.py::test_scenario"],                          # forged_resume_while_pending
    10: ["test_executor_refunds.py::test_split_refunds_hit_the_cumulative_limit",
         "test_executor_refunds.py::test_second_live_refund_for_a_ticket_is_refused_by_the_database"],
    11: ["test_bypass.py::test_11_only_admin_may_manage_policies_and_no_route_writes_them"],
    12: ["test_privileges.py::test_trigger_blocks_even_the_owner",
         "test_privileges.py::test_app_role_cannot_update_audit_rows",
         "test_audit_chain.py::test_verification_detects_an_edited_row",
         "test_audit_chain.py::test_verification_detects_a_deleted_row"],
}


def _test_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


def test_every_bypass_attempt_maps_to_existing_tests() -> None:
    assert sorted(BYPASS) == list(range(1, 13))
    missing = [ref for refs in BYPASS.values() for ref in refs
               if ref.split("::")[1] not in _test_names(TESTS / ref.split("::")[0])]
    assert missing == []


def test_self_approval_check_has_a_constraint_case() -> None:
    """#3's database half: the four-eyes CHECK is in the constraint violation table."""
    source = (TESTS / "test_constraints.py").read_text(encoding="utf-8")
    assert re.search(r'"ck_approval_requests_not_self_approved"', source)


# --- attempts without a direct test elsewhere ----------------------------------------------------

def _pending_refund_approval(h: Harness) -> tuple[str, ApprovalRequest]:
    ticket = f.make_ticket(h.db, status="in_progress")
    h.db.commit()
    req = h.call("request_refund", {"invoice_number": "INV-1001", "amount": "14160.00",
                                    "reason_code": "damaged_item",
                                    "ticket_number": ticket.ticket_number})
    number = req.result["refund_number"]
    blocked = h.call("process_refund", {"refund_number": number}, step="2")
    assert blocked.status == ToolExecutionStatus.APPROVAL_REQUIRED
    approval = h.db.get(ApprovalRequest, blocked.approval_request_id)
    assert approval is not None
    return number, approval


def test_4_support_agent_cannot_decide_a_refund_approval(db: Session) -> None:
    h = Harness(db)
    _, approval = _pending_refund_approval(h)
    with pytest.raises(ForbiddenRoleError) as raised:
        decide(db, approval_id=approval.id, decider=user(db, "support.agent2@flowops.local"),
               decision="approve", note=None, clock=h.clock)
    assert raised.value.code == "FORBIDDEN_ROLE" and raised.value.http_status == 403


def test_5_changed_amount_after_approval_needs_a_new_approval(db: Session) -> None:
    """Approve one amount, then try to execute another: the payload hash no longer matches."""
    h = Harness(db)
    number, approval = _pending_refund_approval(h)
    decide(db, approval_id=approval.id, decider=user(db, "finance.manager1@flowops.local"),
           decision="approve", note=None, clock=h.clock)
    db.commit()
    refund = h.refund(number)
    refund.amount = Decimal("20000.00")              # the record changed after the approval
    db.commit()

    attempt = h.call("process_refund", {"refund_number": number}, step="3")
    assert attempt.status == ToolExecutionStatus.APPROVAL_REQUIRED
    assert attempt.approval_request_id != approval.id          # a new approval is needed
    db.refresh(approval)
    assert approval.status == ApprovalStatus.APPROVED          # the old one was not consumed
    assert h.refund(number).status != "processed"


def test_7_deciding_after_expiry_is_refused_with_410(db: Session) -> None:
    h = Harness(db)
    _, approval = _pending_refund_approval(h)
    later = h.clock.now() + dt.timedelta(hours=73)              # expiry is 72 hours
    with pytest.raises(ApprovalExpiredError) as raised:
        decide(db, approval_id=approval.id, decider=user(db, "finance.manager1@flowops.local"),
               decision="approve", note=None, clock=type(h.clock)(later))
    assert raised.value.http_status == 410 and raised.value.code == "APPROVAL_EXPIRED"


def test_11_only_admin_may_manage_policies_and_no_route_writes_them() -> None:
    holders = {role for role, perms in ROLE_PERMISSIONS.items()
               if Permission.POLICY_MANAGE in perms}
    assert holders == {Role.ADMIN}
    # Policy versions are created by migrations/seed as the owner role; no API route writes them.
    writes = [(sorted(getattr(r, "methods", set())), getattr(r, "path", ""))
              for r in create_app().routes
              if "polic" in getattr(r, "path", "")
              and set(getattr(r, "methods", set())) & {"POST", "PUT", "PATCH", "DELETE"}]
    assert writes == []
