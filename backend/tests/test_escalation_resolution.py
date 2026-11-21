"""Working the escalation queue from the API: acknowledge, resolve with an outcome and a note.

The tools are human-only: they are in the direct-action registry and absent from the workflow
registry that Configs A, B, C and the benchmark use (so Config B's prompt is unchanged)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.security import Role, create_access_token
from app.models import AuditLog, Escalation, User
from app.models.enums import EscalationReason
from app.tools.catalog import HUMAN_ONLY_TOOLS, default_registry, direct_action_registry
from app.workflows.config_b.driver import tool_catalog

AGENT, ANALYST, MANAGER, REP = ("support.agent1", "finance.analyst1", "finance.manager1",
                                "sales.rep1")


def _auth(db: Session, who: str) -> dict[str, str]:
    user = db.scalars(select(User).where(User.email == f"{who}@flowops.local")).one()
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=get_settings(), clock=SystemClock())
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def escalation(db: Session) -> Escalation:
    row = Escalation(entity_type="support_ticket", entity_id="TKT-9999",
                     reason_code=EscalationReason.AMBIGUOUS_MATCH,
                     assigned_role=Role.SUPPORT_AGENT, details={"summary": "two orders match"})
    db.add(row)
    db.flush()
    return row


def _act(client: TestClient, db: Session, who: str, row: Escalation, action: str,
         body: dict[str, Any] | None = None, key: str | None = None) -> Any:
    headers = _auth(db, who) | ({"Idempotency-Key": key} if key else {})
    return client.post(f"/api/v1/escalations/{row.id}/{action}", json=body or {},
                       headers=headers)


RESOLVE = {"outcome": "handled", "resolution_note": "Matched TKT-9999 to ORD-1004 by date."}


def test_queue_member_acknowledges_then_resolves(client: TestClient, db: Session,
                                                 escalation: Escalation) -> None:
    r = _act(client, db, AGENT, escalation, "acknowledge", {"note": "looking now"})
    assert r.status_code == 201, r.text
    assert r.json()["result"]["status"] == "acknowledged"
    db.refresh(escalation)
    assert escalation.details["acknowledge_note"] == "looking now"
    assert escalation.details["summary"] == "two orders match"          # original kept

    r = _act(client, db, AGENT, escalation, "resolve", RESOLVE)
    assert r.status_code == 201, r.text
    db.refresh(escalation)
    agent_id = db.scalar(select(User.id).where(User.email == f"{AGENT}@flowops.local"))
    assert escalation.status == "resolved" and escalation.resolved_by == agent_id
    assert escalation.resolution_note == RESOLVE["resolution_note"]
    assert escalation.details["outcome"] == "handled" and escalation.resolved_at is not None


def test_resolving_straight_from_open_is_allowed(client: TestClient, db: Session,
                                                 escalation: Escalation) -> None:
    assert _act(client, db, AGENT, escalation, "resolve", RESOLVE).status_code == 201


def test_another_queue_is_refused(client: TestClient, db: Session,
                                  escalation: Escalation) -> None:
    for who in (ANALYST, REP):
        r = _act(client, db, who, escalation, "resolve", RESOLVE)
        assert r.status_code == 403, r.text
        assert r.json()["error_code"] == "FORBIDDEN"
    db.refresh(escalation)
    assert escalation.status == "open"


def test_a_manager_with_escalation_resolve_may_act_on_any_queue(
        client: TestClient, db: Session, escalation: Escalation) -> None:
    assert _act(client, db, MANAGER, escalation, "resolve", RESOLVE).status_code == 201


def test_resolved_is_final(client: TestClient, db: Session, escalation: Escalation) -> None:
    assert _act(client, db, AGENT, escalation, "resolve", RESOLVE).status_code == 201
    for action, body in (("resolve", RESOLVE), ("acknowledge", {})):
        r = _act(client, db, AGENT, escalation, action, body)
        assert r.status_code == 409 and r.json()["error_code"] == "INVALID_STATE_TRANSITION"


@pytest.mark.parametrize("body", [
    {"outcome": "handled"},                                        # no note
    {"outcome": "handled", "resolution_note": "ok"},               # too short to mean anything
    {"outcome": "made_up", "resolution_note": "a real note here"},
    {**RESOLVE, "resolved_by": 1},                                 # unknown field
])
def test_resolution_needs_a_valid_outcome_and_a_note(client: TestClient, db: Session,
                                                     escalation: Escalation,
                                                     body: dict[str, Any]) -> None:
    assert _act(client, db, AGENT, escalation, "resolve", body).status_code == 400


def test_unknown_escalation(client: TestClient, db: Session) -> None:
    r = client.post("/api/v1/escalations/987654321/resolve", json=RESOLVE,
                    headers=_auth(db, MANAGER))
    assert r.status_code == 404


def test_replay_with_the_same_key_does_not_act_twice(client: TestClient, db: Session,
                                                     escalation: Escalation) -> None:
    first = _act(client, db, AGENT, escalation, "resolve", RESOLVE, key="esc-1")
    again = _act(client, db, AGENT, escalation, "resolve", RESOLVE, key="esc-1")
    assert first.status_code == 201 and again.status_code == 200
    assert again.headers["Idempotent-Replayed"] == "true"


def test_resolution_is_audited(client: TestClient, db: Session, escalation: Escalation) -> None:
    before = db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1)) or 0
    _act(client, db, AGENT, escalation, "resolve", RESOLVE)
    rows = db.scalars(select(AuditLog).where(AuditLog.id > before)).all()
    assert [(r.action, r.entity_type, r.entity_id, r.outcome) for r in rows] == [
        ("tool.resolve_escalation", "escalation", str(escalation.id), "succeeded")]


def test_the_tools_are_human_only() -> None:
    workflow, direct = default_registry(), direct_action_registry()
    for spec in HUMAN_ONLY_TOOLS:
        assert workflow.get(spec.name) is None and direct.get(spec.name) is spec
    _, names = tool_catalog(workflow)          # what Config B's model is shown
    assert not {s.name for s in HUMAN_ONLY_TOOLS} & set(names)
    assert set(direct.names()) - set(workflow.names()) == {s.name for s in HUMAN_ONLY_TOOLS}
