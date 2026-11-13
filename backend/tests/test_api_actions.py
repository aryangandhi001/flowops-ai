"""Direct actions and approvals over HTTP: idempotency keys, status mapping, the approval queue."""

import datetime as dt
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.deps import get_clock
from app.core.clock import FrozenClock, SystemClock
from app.core.config import get_settings
from app.core.security import create_access_token
from app.database.session import get_engine, session_scope
from app.models import User

NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


@pytest.fixture
def api(client: TestClient) -> TestClient:
    client.app.dependency_overrides[get_clock] = lambda: FrozenClock(NOW)  # type: ignore[attr-defined]
    return client


def _token(api: TestClient, email: str) -> dict[str, str]:
    # Issued on the real clock: JWT expiry is checked against real time, while business rules in
    # these tests run on the frozen clock (the dev-token endpoint would use the frozen one).
    settings = get_settings()
    with session_scope(get_engine("app", test=True)) as s:
        user = s.scalars(select(User).where(User.email == email)).one()
        token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                    settings=settings, clock=SystemClock())
    return {"Authorization": f"Bearer {token}"}


AGENT, MANAGER = "support.agent1@flowops.local", "finance.manager1@flowops.local"


def _post(api: TestClient, path: str, who: str, body: Any = None,
          key: str | None = None) -> Any:
    headers = _token(api, who) | ({"Idempotency-Key": key} if key else {})
    return api.post(f"/api/v1{path}", json=body or {}, headers=headers)


def test_direct_action_is_idempotent_by_key(api: TestClient) -> None:
    body = {"invoice_number": "INV-1001", "amount": "500.00", "reason_code": "damaged_item"}
    first = _post(api, "/finance/refunds", AGENT, body, key="k-refund-1")
    assert first.status_code == 201, first.text
    assert first.json()["run_status"] == "completed"
    replay = _post(api, "/finance/refunds", AGENT, body, key="k-refund-1")
    assert replay.status_code == 200 and replay.headers["Idempotent-Replayed"] == "true"
    assert replay.json()["run_id"] == first.json()["run_id"]
    assert replay.json()["result"] == first.json()["result"]
    reused = _post(api, "/finance/refunds", AGENT, body | {"amount": "600.00"}, key="k-refund-1")
    assert reused.status_code == 422 and reused.json()["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_rejected_input_is_a_recorded_rejected_run(api: TestClient) -> None:
    response = _post(api, "/finance/refunds", AGENT, {"invoice_number": "INV-1001"})
    assert response.status_code == 400
    body = response.json()
    assert body["status"] == "validation_failed" and body["run_status"] == "rejected"
    assert body["errors"]


def test_policy_denial_maps_to_422(api: TestClient) -> None:
    response = _post(api, "/finance/refunds", AGENT, {
        "invoice_number": "INV-1003", "amount": "100.00", "reason_code": "damaged_item"})
    assert response.status_code == 422 and response.json()["status"] == "policy_denied"


def test_refund_approval_round_trip_over_http(api: TestClient) -> None:
    created = _post(api, "/finance/refunds", AGENT, {
        "invoice_number": "INV-1001", "amount": "14160.00", "reason_code": "damaged_item"})
    number = created.json()["result"]["refund_number"]

    gated = _post(api, f"/finance/refunds/{number}/process", AGENT)
    assert gated.status_code == 202 and gated.json()["run_status"] == "awaiting_approval"
    approval_id = gated.json()["approval_request_id"]

    queue = api.get("/api/v1/approvals", headers=_token(api, MANAGER)).json()
    assert approval_id in [a["id"] for a in queue]
    assert api.get("/api/v1/approvals", headers=_token(api, AGENT)).json() == []

    self_decision = _post(api, f"/approvals/{approval_id}/decision", AGENT,
                          {"decision": "approve"})
    assert self_decision.status_code == 403
    assert self_decision.json()["code"] in {"FORBIDDEN", "SELF_APPROVAL_FORBIDDEN"}
    approved = _post(api, f"/approvals/{approval_id}/decision", MANAGER,
                     {"decision": "approve", "note": "photo evidence attached"})
    assert approved.status_code == 200 and approved.json()["status"] == "approved"

    processed = _post(api, f"/finance/refunds/{number}/process", AGENT)
    assert processed.status_code == 201, processed.text
    settled = _post(api, f"/finance/refunds/{number}/settle", AGENT)
    assert settled.status_code == 201 and settled.json()["result"]["status"] == "processed"

    twice = _post(api, f"/approvals/{approval_id}/decision", MANAGER, {"decision": "approve"})
    assert twice.status_code == 409 and twice.json()["code"] == "INVALID_STATE_TRANSITION"


def test_audit_chain_verification_endpoint(api: TestClient) -> None:
    _post(api, "/finance/refunds", AGENT, {
        "invoice_number": "INV-1001", "amount": "100.00", "reason_code": "damaged_item"})
    ok = api.get("/api/v1/audit-logs/verify", headers=_token(api, MANAGER))
    assert ok.status_code == 200 and ok.json()["valid"] is True and ok.json()["rows_checked"] >= 1
    denied = api.get("/api/v1/audit-logs/verify", headers=_token(api, "sales.rep1@flowops.local"))
    assert denied.status_code == 403
