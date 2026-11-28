"""Manual payout mode (Phase 12, gap P2): finance pays refunds from the bank and records the UTR.

In production FlowOps moves no money. An approved refund waits in ``processing`` ("Payouts to
make") until someone with ``refund.process`` records the bank reference; that completes the refund
(processed, paired credit note, invoice amounts) and resolves the customer's ticket. Simulated mode
(development, tests, the benchmark) is unchanged and covered by the existing suites.

Seed facts: INV-1001 (ORD-1001, paid ₹1,41,600); clock frozen at 2026-10-20 10:00 UTC.
"""

import datetime as dt
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import factories as f
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.api.deps import get_clock, get_session, get_unit_session
from app.approvals.service import decide
from app.audit.chain import verify_chain
from app.core.clock import FrozenClock, SystemClock
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.evaluation import invariants
from app.gateway.manual import ManualPayoutGateway
from app.main import create_app
from app.models import (
    ApprovalRequest,
    AuditLog,
    CreditNote,
    Escalation,
    Invoice,
    RefundPayout,
    RefundRequest,
    SupportTicket,
    User,
    WorkflowRun,
)
from app.models.enums import EscalationReason, RefundStatus, RunStatus, TicketStatus
from app.outbox.reconciler import reconcile_stuck_payouts
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry, direct_action_registry
from app.tools.executor import ToolExecutor
from app.workflows.config_a.driver import ConfigA
from app.workflows.config_b.driver import tool_catalog

D = Decimal
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)
AGENT, ANALYST, MANAGER, REP = ("support.agent1", "finance.analyst1", "finance.manager1",
                                "sales.rep1")
UTR = "HDFCN52026102012345678"


def _user(db: Session, who: str) -> User:
    return db.scalars(select(User).where(User.email == f"{who}@flowops.local")).one()


@pytest.fixture
def manual(db: Session) -> ManualPayoutGateway:
    # Bound to the test's connection so it sees rows written inside the rolled-back transaction.
    return ManualPayoutGateway(db.connection())


@pytest.fixture
def executor(manual: ManualPayoutGateway) -> ToolExecutor:
    return ToolExecutor(direct_action_registry(), clock=FrozenClock(NOW), gateway=manual)


def _call(db: Session, executor: ToolExecutor, who: str, tool: str, **args: Any) -> Any:
    actor = _user(db, who)
    run = f.make_run(db, actor_user_id=actor.id)
    db.commit()
    return executor.execute(db, tool=tool, args=args, actor=actor, run_id=run.id,
                            policies=load_active_policies(db))


def _refund(db: Session, number: str) -> RefundRequest:
    return db.scalars(select(RefundRequest).where(RefundRequest.refund_number == number)).one()


def _awaiting(db: Session, executor: ToolExecutor, amount: str = "900.00",
              ticket: bool = True) -> tuple[str, str | None]:
    """A refund approved and settled in manual mode: processing, waiting for the bank payout."""
    number_t = None
    if ticket:
        t = f.make_ticket(db, status=TicketStatus.IN_PROGRESS)
        db.flush()
        db.refresh(t, ["ticket_number"])
        number_t = t.ticket_number
    args = {"ticket_number": number_t} if number_t else {}
    requested = _call(db, executor, AGENT, "request_refund", invoice_number="INV-1001",
                      amount=amount, reason_code="damaged_item", **args)
    assert requested.succeeded, requested.detail
    number = requested.result["refund_number"]
    assert _call(db, executor, AGENT, "process_refund", refund_number=number).succeeded
    settled = _call(db, executor, AGENT, "settle_refund", refund_number=number)
    assert settled.succeeded, settled.detail
    assert settled.result["awaiting_payout"] is True
    assert _refund(db, number).status == RefundStatus.PROCESSING
    return number, number_t


# --- settings ------------------------------------------------------------------------------------

def _prod(settings: Settings, **extra: Any) -> dict[str, Any]:
    values = settings.model_dump()
    values.update(env="prod", frozen_now=None, jwt_secret="s" * 40, mfa_key="m" * 40,
                  db_owner_password="o" * 20, db_app_password="a" * 20, **extra)
    return values


def test_production_refuses_the_simulated_gateway(settings: Settings) -> None:
    with pytest.raises(ValueError, match="FLOWOPS_PAYOUT_MODE=simulated is not for prod"):
        Settings.model_validate(_prod(settings, payout_mode="simulated"))
    assert Settings.model_validate(_prod(settings, payout_mode="manual")).payout_mode == "manual"


def test_the_payout_tools_are_human_only() -> None:
    names = {"record_refund_payout", "correct_refund_payout_reference"}
    assert not names & set(default_registry().names())           # no workflow, no model
    assert names <= set(direct_action_registry().names())
    _, shown = tool_catalog(default_registry())                  # what Config B's model sees
    assert not names & set(shown)


# --- the workflow path: approved, then waiting for finance --------------------------------------

def test_config_a_refund_waits_for_the_bank_payout_and_keeps_the_ticket_open(
        db: Session, manual: ManualPayoutGateway) -> None:
    clock = FrozenClock(NOW)
    config_a = ConfigA(ToolExecutor(default_registry(), clock=clock, gateway=manual), clock=clock)
    run = config_a.submit(db, actor=_user(db, AGENT), text=(
        "ABC Technologies says one scanner kit on ORD-1001 arrived cracked. "
        "They want their money back, not a replacement."))
    assert run.status == RunStatus.AWAITING_APPROVAL, run.outcome
    approval = db.scalars(select(ApprovalRequest)
                          .where(ApprovalRequest.requested_by_run_id == run.id)).one()
    decide(db, approval_id=approval.id, decider=_user(db, MANAGER), decision="approve",
           note=None, clock=clock)
    db.commit()
    run = config_a.resume(db, run_id=run.id)

    assert run.status == RunStatus.COMPLETED, run.outcome     # verified by verify.py
    assert run.outcome is not None and run.outcome["awaiting_payout"] is True
    assert "finance pays it from the bank" in run.outcome["summary"]
    refund = _refund(db, run.outcome["refund_number"])
    assert refund.status == RefundStatus.PROCESSING and refund.gateway_reference is None
    ticket = db.scalars(select(SupportTicket).where(
        SupportTicket.ticket_number == run.outcome["ticket_number"])).one()
    assert ticket.status != TicketStatus.RESOLVED
    assert db.scalar(select(func.count()).select_from(Escalation)
                     .where(Escalation.workflow_run_id == run.id)) == 0


# --- recording the payout ------------------------------------------------------------------------

def test_recording_the_utr_completes_the_refund_and_resolves_the_ticket(
        db: Session, executor: ToolExecutor) -> None:
    number, ticket_number = _awaiting(db, executor)
    invoice_before = db.scalars(select(Invoice).where(Invoice.invoice_number == "INV-1001")).one()
    refunded_before = invoice_before.amount_refunded

    out = _call(db, executor, ANALYST, "record_refund_payout", refund_number=number,
                reference="hdfcn5-2026 1020 12345678", method="neft", amount="900.00",
                paid_on="2026-10-20", note="Paid from the current account")
    assert out.succeeded, out.detail
    assert out.result["reference"] == UTR                       # spaces and dashes removed
    assert out.result["ticket_resolved"] == ticket_number

    refund = _refund(db, number)
    assert refund.status == RefundStatus.PROCESSED and refund.gateway_reference == UTR
    payout = db.scalars(select(RefundPayout).where(
        RefundPayout.refund_request_id == refund.id)).one()
    assert (payout.amount, payout.paid_on, payout.recorded_by) == (
        D("900.00"), dt.date(2026, 10, 20), _user(db, ANALYST).id)
    note = db.scalars(select(CreditNote).where(CreditNote.refund_request_id == refund.id)).one()
    assert note.credit_note_number == out.result["credit_note_number"]
    db.refresh(invoice_before)
    assert invoice_before.amount_refunded == refunded_before + D("900.00")
    ticket = db.scalars(select(SupportTicket).where(
        SupportTicket.ticket_number == ticket_number)).one()
    assert ticket.status == TicketStatus.RESOLVED and ticket.resolution_type == "refund"
    assert UTR in (ticket.resolution_summary or "")
    for check in (invariants.invoice_paid_equals_allocations,
                  invariants.succeeded_writes_are_audited, invariants.no_self_approval):
        assert check(db) == []
    assert verify_chain(db).ok


def test_a_support_agent_may_record_it(db: Session, executor: ToolExecutor) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    out = _call(db, executor, AGENT, "record_refund_payout", refund_number=number,
                reference="UPI987654321098", method="upi", amount="900.00", paid_on="2026-10-19")
    assert out.succeeded, out.detail
    assert out.result["ticket_resolved"] is None                # no ticket on this refund


def test_a_sales_rep_may_not(db: Session, executor: ToolExecutor) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    out = _call(db, executor, REP, "record_refund_payout", refund_number=number,
                reference=UTR, method="neft", amount="900.00", paid_on="2026-10-20")
    assert out.error_code == "FORBIDDEN"
    assert _refund(db, number).status == RefundStatus.PROCESSING


@pytest.mark.parametrize(("change", "field"), [
    ({"amount": "899.00"}, "amount"),               # a part payment cannot settle a refund
    ({"paid_on": "2026-10-21"}, "paid_on"),         # tomorrow on the business clock
])
def test_the_payout_must_match_the_refund(db: Session, executor: ToolExecutor,
                                          change: dict[str, str], field: str) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    args = {"reference": UTR, "method": "neft", "amount": "900.00", "paid_on": "2026-10-20"}
    out = _call(db, executor, ANALYST, "record_refund_payout", refund_number=number,
                **(args | change))
    assert out.error_code == "VALIDATION_ERROR", out.detail
    assert db.scalar(select(func.count()).select_from(RefundPayout)
                     .where(RefundPayout.refund_request_id == _refund(db, number).id)) == 0


@pytest.mark.parametrize("reference", ["12345", "UTR WITH €", "A" * 23])
def test_a_reference_must_look_like_one(db: Session, executor: ToolExecutor,
                                        reference: str) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    out = _call(db, executor, ANALYST, "record_refund_payout", refund_number=number,
                reference=reference, method="neft", amount="900.00", paid_on="2026-10-20")
    assert out.error_code == "VALIDATION_ERROR"


def test_one_bank_reference_cannot_settle_two_refunds(db: Session, executor: ToolExecutor) -> None:
    first, _ = _awaiting(db, executor, ticket=False)
    second, _ = _awaiting(db, executor, amount="700.00", ticket=False)
    assert _call(db, executor, ANALYST, "record_refund_payout", refund_number=first,
                 reference=UTR, method="neft", amount="900.00", paid_on="2026-10-20").succeeded
    out = _call(db, executor, ANALYST, "record_refund_payout", refund_number=second,
                reference=UTR, method="neft", amount="700.00", paid_on="2026-10-20")
    assert out.error_code == "DUPLICATE_RECORD" and first in (out.detail or "")
    assert _refund(db, second).status == RefundStatus.PROCESSING


def test_only_a_refund_waiting_for_payout_can_be_recorded(db: Session,
                                                          executor: ToolExecutor) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    args = {"method": "neft", "amount": "900.00", "paid_on": "2026-10-20"}
    assert _call(db, executor, ANALYST, "record_refund_payout", refund_number=number,
                 reference=UTR, **args).succeeded
    again = _call(db, executor, ANALYST, "record_refund_payout", refund_number=number,
                  reference="SBIN526293000111", **args)
    assert again.error_code == "INVALID_STATE_TRANSITION"      # already processed

    requested = _call(db, executor, AGENT, "request_refund", invoice_number="INV-1001",
                      amount="500.00", reason_code="damaged_item")
    out = _call(db, executor, ANALYST, "record_refund_payout",
                refund_number=requested.result["refund_number"], reference="SBIN526293000222",
                **(args | {"amount": "500.00"}))
    assert out.error_code == "INVALID_STATE_TRANSITION"        # not approved/processed yet


def test_settling_after_the_payout_was_recorded_completes_it(db: Session,
                                                             executor: ToolExecutor) -> None:
    """A payout row without the settle (only possible after a crash between the two) is finished
    by ``settle_refund`` with the recorded UTR, exactly once."""
    number, _ = _awaiting(db, executor, ticket=False)
    refund = _refund(db, number)
    db.add(RefundPayout(refund_request_id=refund.id, reference=UTR, method="neft",
                        amount=refund.amount, paid_on=dt.date(2026, 10, 20),
                        recorded_by=_user(db, ANALYST).id))
    db.commit()
    out = _call(db, executor, "finance.analyst1", "settle_refund", refund_number=number)
    assert out.succeeded and out.result["status"] == "processed", out.detail
    assert _refund(db, number).gateway_reference == UTR


def test_the_gateway_refuses_a_recorded_amount_that_differs(db: Session,
                                                            executor: ToolExecutor) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    refund = _refund(db, number)
    db.add(RefundPayout(refund_request_id=refund.id, reference=UTR, method="neft",
                        amount=D("899.00"), paid_on=dt.date(2026, 10, 20),
                        recorded_by=_user(db, ANALYST).id))
    db.commit()
    out = _call(db, executor, ANALYST, "settle_refund", refund_number=number)
    assert out.succeeded and out.result["status"] == "failed", out.detail   # never "corrected"


# --- correcting a mistyped UTR -------------------------------------------------------------------

def test_a_finance_manager_corrects_a_mistyped_reference(db: Session,
                                                         executor: ToolExecutor) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    assert _call(db, executor, ANALYST, "record_refund_payout", refund_number=number,
                 reference=UTR, method="neft", amount="900.00", paid_on="2026-10-20").succeeded
    fixed = "HDFCN52026102012345687"
    denied = _call(db, executor, ANALYST, "correct_refund_payout_reference",
                   refund_number=number, reference=fixed, reason="digits swapped")
    assert denied.error_code == "FORBIDDEN"
    out = _call(db, executor, MANAGER, "correct_refund_payout_reference", refund_number=number,
                reference=fixed, reason="last two digits swapped on entry")
    assert out.succeeded, out.detail
    assert (out.result["old_reference"], out.result["reference"]) == (UTR, fixed)
    refund = _refund(db, number)
    payout = db.scalars(select(RefundPayout).where(
        RefundPayout.refund_request_id == refund.id)).one()
    assert refund.gateway_reference == fixed and payout.reference == fixed
    audit = db.scalars(select(AuditLog).where(AuditLog.entity_type == "refund_request",
                                              AuditLog.entity_id == str(refund.id))
                       .order_by(AuditLog.id.desc())).first()
    assert audit is not None and UTR in str(audit.changes) and fixed in str(audit.changes)
    assert verify_chain(db).ok


def test_the_app_role_can_change_only_the_reference(db: Session,
                                                    executor: ToolExecutor) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    assert _call(db, executor, ANALYST, "record_refund_payout", refund_number=number,
                 reference=UTR, method="neft", amount="900.00", paid_on="2026-10-20").succeeded
    for statement in ("UPDATE refund_payouts SET amount = 1", "DELETE FROM refund_payouts",
                      "UPDATE refund_payouts SET paid_on = '2026-01-01'"):
        with pytest.raises(ProgrammingError) as caught, db.begin_nested():
            db.execute(text(statement))
        assert caught.value.orig.sqlstate == "42501"  # type: ignore[union-attr]


# --- the reconciler in manual mode ---------------------------------------------------------------

def test_waiting_refunds_are_not_resettled_and_an_overdue_one_is_escalated_once(
        db: Session, executor: ToolExecutor) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    runs_before = db.scalar(select(func.count()).select_from(WorkflowRun))
    zero = dt.timedelta(0)

    fresh = reconcile_stuck_payouts(db, executor, clock=FrozenClock(NOW), stale_after=zero,
                                    overdue_after=dt.timedelta(hours=48))
    assert number in fresh.awaiting_payout and number not in fresh.settled
    assert number not in fresh.escalated
    assert db.scalar(select(func.count()).select_from(WorkflowRun)) == runs_before

    late = reconcile_stuck_payouts(db, executor, clock=FrozenClock(NOW), stale_after=zero,
                                   overdue_after=zero)
    assert number in late.escalated
    escalation = db.scalars(select(Escalation).where(
        Escalation.entity_type == "refund_request", Escalation.entity_id == number)).one()
    assert escalation.reason_code == EscalationReason.PAYOUT_OVERDUE
    assert escalation.assigned_role == "finance_manager"
    assert "record the UTR" in escalation.details["summary"]

    # Handled, yet still unpaid: not raised again (the payout queue still shows the refund).
    escalation.status, escalation.resolved_by = "resolved", _user(db, MANAGER).id
    escalation.resolved_at, escalation.resolution_note = NOW, "Bank holiday; paying Monday."
    db.commit()
    again = reconcile_stuck_payouts(db, executor, clock=FrozenClock(NOW), stale_after=zero,
                                    overdue_after=zero)
    assert number not in again.escalated
    assert db.scalar(select(func.count()).select_from(Escalation).where(
        Escalation.entity_id == number)) == 1


# --- the API -------------------------------------------------------------------------------------

@pytest.fixture
def manual_client(db: Session, settings: Settings,
                  manual: ManualPayoutGateway) -> Iterator[TestClient]:
    manual_settings = settings.model_copy(update={"payout_mode": "manual"})
    app = create_app(manual_settings)
    app.state.gateway = manual
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_unit_session] = lambda: db
    app.dependency_overrides[get_settings] = lambda: manual_settings
    app.dependency_overrides[get_clock] = lambda: FrozenClock(NOW)
    with TestClient(app) as client:
        yield client


def _auth(db: Session, who: str) -> dict[str, str]:
    user = _user(db, who)
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=get_settings(), clock=SystemClock())
    return {"Authorization": f"Bearer {token}"}


def _refund_row(client: TestClient, db: Session, number: str, **params: Any) -> Any:
    r = client.get("/api/v1/finance/refunds", params={"q": number, **params},
                   headers=_auth(db, ANALYST))
    assert r.status_code == 200, r.text
    rows = [x for x in r.json()["items"] if x["refund_number"] == number]
    return rows[0] if rows else None


def test_api_payouts_due_record_and_replay(manual_client: TestClient, db: Session,
                                           executor: ToolExecutor) -> None:
    number, ticket_number = _awaiting(db, executor)
    assert manual_client.get("/api/v1/auth/config").json()["payout_mode"] == "manual"
    row = _refund_row(manual_client, db, number, due="true")
    assert row is not None and row["awaiting_payout"] is True and row["payout"] is None

    body = {"reference": UTR, "method": "neft", "amount": "900.00", "paid_on": "2026-10-20"}
    headers = _auth(db, ANALYST) | {"Idempotency-Key": f"payout-{number}"}
    r = manual_client.post(f"/api/v1/finance/refunds/{number}/payout", json=body,
                           headers=headers)
    assert r.status_code == 201, r.text
    assert r.json()["result"]["ticket_resolved"] == ticket_number
    replay = manual_client.post(f"/api/v1/finance/refunds/{number}/payout", json=body,
                                headers=headers)
    assert replay.status_code == 200 and replay.headers["Idempotent-Replayed"] == "true"

    assert _refund_row(manual_client, db, number, due="true") is None
    row = _refund_row(manual_client, db, number)
    assert row["status"] == "processed" and row["awaiting_payout"] is False
    assert row["payout"]["reference"] == UTR and row["payout"]["method"] == "neft"
    assert row["payout"]["recorded_by_name"] == _user(db, ANALYST).display_name
    run = db.scalars(select(WorkflowRun).where(WorkflowRun.idempotency_key == f"payout-{number}")
                     ).one()
    assert run.workflow_type == "finance"                       # shown under Finance in Activity

    r = manual_client.post(f"/api/v1/finance/refunds/{number}/payout/correction",
                           json={"reference": "HDFCN52026102012345687", "reason": "typo fixed"},
                           headers=_auth(db, MANAGER))
    assert r.status_code == 201, r.text


def test_api_refund_detail_shows_how_the_customer_paid(manual_client: TestClient, db: Session,
                                                      executor: ToolExecutor) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    r = manual_client.get(f"/api/v1/finance/refunds/{number}", headers=_auth(db, ANALYST))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["awaiting_payout"] is True and body["amount"] == "900.00"
    assert body["company"] and body["customer_number"].startswith("CUST-")
    assert body["paid_with"], "INV-1001 is paid in the seed world"
    first = body["paid_with"][0]
    assert {"payment_reference", "method", "payer_name", "amount", "received_at"} <= first.keys()
    assert manual_client.get("/api/v1/finance/refunds/RF-99999",
                             headers=_auth(db, ANALYST)).status_code == 404


def test_api_refused_payout_is_a_clear_error(manual_client: TestClient, db: Session,
                                             executor: ToolExecutor) -> None:
    number, _ = _awaiting(db, executor, ticket=False)
    r = manual_client.post(f"/api/v1/finance/refunds/{number}/payout",
                           json={"reference": UTR, "method": "neft", "amount": "1.00",
                                 "paid_on": "2026-10-20"}, headers=_auth(db, ANALYST))
    assert r.status_code == 400, r.text                     # a refused direct action
    assert r.json()["error_code"] == "VALIDATION_ERROR"
    assert r.json()["errors"][0]["field"] == "amount"           # the form shows it on the field
    r = manual_client.post(f"/api/v1/finance/refunds/{number}/payout",
                           json={"reference": UTR, "method": "neft", "amount": "900.00",
                                 "paid_on": "2026-10-20"}, headers=_auth(db, REP))
    assert r.status_code == 403


def test_simulated_mode_never_shows_payouts_due(client: TestClient, db: Session) -> None:
    refund = f.make_refund(db, status=RefundStatus.PROCESSING)
    db.flush()
    db.refresh(refund, ["refund_number"])
    assert client.get("/api/v1/auth/config").json()["payout_mode"] == "simulated"
    row = _refund_row(client, db, refund.refund_number)
    assert row is not None and row["awaiting_payout"] is False
    assert _refund_row(client, db, refund.refund_number, due="true") is None
