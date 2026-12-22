"""Data retention and erasure (Phase 13, gap P10; India's DPDP Act 2023).

Erasure finds a contact's name, email and phone in every place free text can hold them, replaces
whole values only (a similar name elsewhere is untouched), leaves business records and the audit
trail alone, and the chain still verifies. Retention clears old free text on schedule and nothing
younger. A meta-test makes every text or JSON column choose a side, so a new column cannot quietly
escape erasure.
"""

import datetime as dt
from typing import Any

import factories as f
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.audit.chain import verify_chain
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.security import create_access_token
from app.models import AuditLog, Contact, User
from app.models.enums import RunStatus

NAME, EMAIL, PHONE = "Ravi Kumar", "ravi.kumar@acme.example", "+91 98765 43210"
OTHER = "Ravi Kumaran"                                  # a different person, similar name
MENTION = f"Please call {NAME} ({EMAIL}, {PHONE}). {OTHER} is copied."
CLEARED = "[cleared after the retention period]"

# Every text/JSON column of the public schema, by what erasure does with it. Keep in step with
# migrations/versions/0009_retention.py SCRUBBED; the meta-test below fails on any new column.
SCRUBBED = {
    "support_tickets": {"subject", "description", "resolution_summary"},
    "workflow_runs": {"request_text", "request_payload", "outcome", "error_detail"},
    "workflow_steps": {"input_summary", "output_summary", "error_detail"},
    "tool_executions": {"args_redacted", "result", "error_detail"},
    "llm_calls": {"output_json", "error_detail"},
    "approval_requests": {"reason", "decision_note"},
    "escalations": {"details", "resolution_note"},
    "domain_events": {"payload", "last_error"},
    "notifications": {"subject", "body_text", "body_html"},
    "leads": {"disqualification_reason"},
    # migration 0011: whole values, by the sender's email address (or a mention in the message)
    "enquiries": {"contact_name", "company_name", "email", "phone", "message"},
}
TOMBSTONED = {"contacts": {"full_name", "email", "phone", "title"}}
# Kept on purpose: business and accounting records (8 years by law), authorisation records whose
# hash binds an action, the immutable audit trail, staff accounts, codes and identifiers.
KEPT = {
    "approval_requests": {"payload", "payload_hash", "policy_refs", "action_type", "entity_type",
                          "required_role", "status"},
    "audit_logs": {"actor_type", "action", "entity_type", "entity_id", "changes", "policy_refs",
                   "outcome", "prev_hash", "row_hash"},
    "payments": {"payment_reference", "currency", "payer_name", "memo", "method", "status"},
    "credit_notes": {"credit_note_number", "currency", "reason_code", "reason_text", "status"},
    "refund_payouts": {"reference", "method", "note"},
    "refund_requests": {"refund_number", "currency", "reason_code", "status", "gateway_reference",
                        "failure_reason"},
    "companies": {"name", "normalized_name", "domain", "industry"},
    "users": {"email", "display_name", "role", "password_hash", "mfa_nonce"},
    "notifications": {"kind", "dedupe_key", "recipient_email", "status", "last_error"},
}
NO_PERSONAL_DATA = {
    "alembic_version", "business_policies", "customers", "demo_install", "invoice_balances",
    "invoices",
    "mfa_recovery_codes", "opportunities", "orders", "password_reset_tokens", "policy_chunks",
    "policy_documents", "products", "quotes", "rate_limit_buckets", "sim_gateway_payouts",
    "system_alerts", "system_heartbeats",
}
CODE_COLUMNS = {   # identifiers, statuses and enum-like codes inside tables that also hold text
    "support_tickets": {"ticket_number", "channel", "category", "priority", "status",
                        "resolution_type"},
    "workflow_runs": {"idempotency_key", "request_hash", "system_config", "channel",
                      "workflow_type", "intent", "status", "current_node", "error_code"},
    "workflow_steps": {"node", "status", "error_code"},
    "tool_executions": {"tool_name", "idempotency_key", "args_hash", "status", "policy_decision",
                        "error_code"},
    "llm_calls": {"provider", "model", "purpose", "prompt_version", "status", "request_hash"},
    "escalations": {"entity_type", "entity_id", "reason_code", "assigned_role", "status"},
    "domain_events": {"event_type", "aggregate_type", "status"},
    "leads": {"source", "status"},
    "enquiries": {"reference", "status", "review_reason"},
}


def test_every_text_column_is_classified(db: Session) -> None:
    rows = db.execute(text(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND data_type IN ('text', 'character varying', 'jsonb')"))
    unclassified = []
    for table, column in rows:
        if table in NO_PERSONAL_DATA:
            continue
        known = (SCRUBBED.get(table, set()) | TOMBSTONED.get(table, set())
                 | KEPT.get(table, set()) | CODE_COLUMNS.get(table, set()))
        if column not in known:
            unclassified.append(f"{table}.{column}")
    assert not unclassified, ("classify these columns in test_retention.py (and add free-text "
                              f"ones to migration 0009's SCRUBBED): {sorted(unclassified)}")


def _seed_mentions(s: Session) -> dict[str, Any]:
    company = f.make_company(s)
    person = f.make_contact(s, company_id=company.id, full_name=NAME, email=EMAIL, phone=PHONE,
                            title="Purchase head")
    other = f.make_contact(s, company_id=company.id, full_name=OTHER,
                           email="ravi.kumaran@acme.example")
    run = f.make_run(s, request_text=MENTION, request_payload={"note": MENTION},
                     status=RunStatus.COMPLETED, outcome={"message": MENTION},
                     started_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5),
                     finished_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=4))
    rows = {
        "ticket": f.make_ticket(s, subject=f"Call back {NAME}", description=MENTION),
        "step": f.make_step(s, run_id=run.id, input_summary={"text": MENTION}),
        "execution": f.make_tool_execution(s, run_id=run.id, args_redacted={"contact": NAME},
                                           result={"phone": PHONE}),
        "llm": f.make_llm_call(s, run_id=run.id, output_json={"summary": MENTION}),
        "approval": f.make_approval(s, reason=MENTION),
        "escalation": f.make_escalation(s, details={"summary": MENTION}),
        "event": f.make_event(s, payload={"contact": {"name": NAME, "email": EMAIL}}),
        "email": f.make_notification(s, subject=f"About {NAME}", body_text=MENTION,
                                     body_html=f"<p>{MENTION}</p>"),
    }
    s.flush()
    return {"person": person, "other": other, "run": run, **rows}


def _texts(s: Session, seeded: dict[str, Any]) -> list[str]:
    for row in seeded.values():
        s.refresh(row)
    run, t = seeded["run"], seeded
    return [run.request_text, str(run.request_payload), str(run.outcome), t["ticket"].subject,
            t["ticket"].description, str(t["step"].input_summary),
            str(t["execution"].args_redacted),
            str(t["execution"].result), str(t["llm"].output_json), t["approval"].reason,
            str(t["escalation"].details), str(t["event"].payload), t["email"].subject,
            t["email"].body_text, t["email"].body_html]


def test_erasure_finds_the_contact_everywhere_and_spares_a_similar_name(db: Session) -> None:
    seeded = _seed_mentions(db)
    person, other = seeded["person"], seeded["other"]
    counts = db.scalar(text("SELECT flowops_erase_contact(:id)"), {"id": person.id})
    assert counts and counts["support_tickets.description"] == 1
    for value in _texts(db, seeded):
        assert NAME not in value.replace(OTHER, ""), value
        assert EMAIL not in value and PHONE not in value, value
        assert "[erased]" in value, value
    assert OTHER in seeded["ticket"].description                # whole values only
    db.refresh(person)
    db.refresh(other)
    assert person.full_name == f"Erased contact #{person.id}" and person.phone is None
    assert person.email == f"erased-{person.id}@erased.invalid" and person.erased_at is not None
    assert other.full_name == OTHER and other.erased_at is None
    with pytest.raises(DBAPIError, match="already erased"), db.begin_nested():
        db.scalar(text("SELECT flowops_erase_contact(:id)"), {"id": person.id})


def test_erasure_through_the_api_is_for_admins_and_audited(client: TestClient,
                                                           db: Session) -> None:
    seeded = _seed_mentions(db)
    person = seeded["person"]

    def bearer(email: str) -> dict[str, str]:
        user = db.scalars(select(User).where(User.email == email)).one()
        token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                    settings=get_settings(), clock=SystemClock(),
                                    token_version=user.token_version)
        return {"Authorization": f"Bearer {token}"}

    url = f"/api/v1/contacts/{person.id}/erase"
    body = {"reason": "DPDP request, ticket TCK-1001", "confirm_name": NAME}
    assert client.post(url, headers=bearer("sales.manager1@flowops.local"),
                       json=body).status_code == 403
    wrong = client.post(url, headers=bearer("admin@flowops.local"),
                        json={**body, "confirm_name": "Ravi"})
    assert wrong.status_code == 400 and "full name" in wrong.json()["detail"]
    spaced = {**body, "confirm_name": " ravi  KUMAR "}       # case and spacing do not matter
    ok = client.post(url, headers=bearer("admin@flowops.local"), json=spaced)
    assert ok.status_code == 200, ok.text
    assert ok.json()["contact"]["erased_at"] and ok.json()["scrubbed"]
    again = client.post(url, headers=bearer("admin@flowops.local"), json=body)
    assert again.status_code == 409
    audit = db.scalars(select(AuditLog).where(AuditLog.action == "contact.erased")
                       .order_by(AuditLog.id.desc())).first()
    assert audit is not None and audit.entity_id == str(person.id)
    assert NAME not in str(audit.changes) and EMAIL not in str(audit.changes)
    assert verify_chain(db).ok


def test_new_audit_rows_carry_no_contact_names(db: Session) -> None:
    from app.audit.chain import AuditEvent, append_audit
    from app.models.enums import ActorType, AuditOutcome
    row = append_audit(db, AuditEvent(
        actor_type=ActorType.SYSTEM, action="contact.create", entity_type="contact",
        outcome=AuditOutcome.SUCCEEDED,
        changes={"full_name": NAME, "email": EMAIL, "phone": PHONE, "contact_id": 7,
                 "lead": {"contact_name": NAME}}), clock=SystemClock())
    assert NAME not in str(row.changes) and EMAIL not in str(row.changes)
    assert PHONE not in str(row.changes) and row.changes["contact_id"] == 7
    assert verify_chain(db).ok


# --- retention ------------------------------------------------------------------------------------

def _age(s: Session, table: str, row_id: Any, days: int, column: str = "updated_at") -> None:
    s.execute(text(f"UPDATE {table} SET {column} = now() - make_interval(days => :d) "
                   "WHERE id = :id"), {"d": days, "id": row_id})


def test_retention_clears_old_text_and_nothing_younger(owner_db: Session) -> None:
    s = owner_db
    times = {"started_at": dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5),
             "finished_at": dt.datetime.now(dt.UTC) - dt.timedelta(minutes=4)}
    old = f.make_run(s, request_text=MENTION, request_payload={"note": MENTION},
                     status=RunStatus.COMPLETED, **times)
    young = f.make_run(s, request_text=MENTION, status=RunStatus.COMPLETED, **times)
    paused = f.make_run(s, request_text=MENTION, status=RunStatus.AWAITING_APPROVAL)
    step = f.make_step(s, run_id=old.id, input_summary={"text": MENTION})
    execution = f.make_tool_execution(s, run_id=old.id, args_redacted={"note": MENTION},
                                      result={"ok": True})
    sent = f.make_notification(s, body_text=MENTION, status="sent", attempts=1,
                               sent_at=dt.datetime.now(dt.UTC))
    s.flush()
    for run in (old, paused):
        _age(s, "workflow_runs", run.id, 400)
    _age(s, "notifications", sent.id, 100)
    counts = s.scalar(text("SELECT flowops_apply_retention(365, 90)"))
    assert counts["runs"] >= 1 and counts["emails"] >= 1
    for row in (old, young, paused, step, execution, sent):
        s.refresh(row)
    assert old.request_text == CLEARED and old.request_payload == {}
    assert step.input_summary is None and execution.args_redacted == {} and execution.result is None
    assert young.request_text == MENTION                       # younger than a year
    assert paused.request_text == MENTION                      # not finished: never cleared
    assert sent.body_text == CLEARED
    assert verify_chain(s).ok


def test_retention_refuses_too_short_periods_and_is_owner_only(owner_db: Session,
                                                               db: Session) -> None:
    with pytest.raises(DBAPIError, match="retention too short"), owner_db.begin_nested():
        owner_db.scalar(text("SELECT flowops_apply_retention(1, 1)"))
    with pytest.raises(DBAPIError, match="permission denied"), db.begin_nested():
        db.scalar(text("SELECT flowops_apply_retention(365, 90)"))


def test_contacts_model_knows_erased_at() -> None:
    assert "erased_at" in Contact.__table__.c
