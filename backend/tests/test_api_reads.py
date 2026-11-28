"""Phase 8 read API (``04`` §2.2-§2.6): shapes, money as strings, keyset pages, permissions,
benchmark reports. Every route the dashboard reads is listed in ``UI_READS`` and checked on the
seeded test database (the "UI contract")."""

import re
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.security import create_access_token
from app.models import User

MONEY = re.compile(r"^-?\d+\.\d{2}$")


def auth(db: Session, who: str) -> dict[str, str]:
    user = db.scalar(select(User).where(User.email == f"{who}@flowops.local"))
    assert user is not None
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=get_settings(), clock=SystemClock())
    return {"Authorization": f"Bearer {token}"}


# (path, a role allowed to read it, a role refused, money fields to check)
UI_READS: list[tuple[str, str, str | None, tuple[str, ...]]] = [
    ("/api/v1/workflow-runs", "finance.manager1", None, ()),
    ("/api/v1/sales/leads", "sales.rep1", None, ()),   # every staff role has sales.read
    ("/api/v1/sales/opportunities", "sales.rep1", None, ()),   # every staff role has sales.read
    ("/api/v1/sales/quotes", "sales.rep1", None, ("subtotal", "total")),
    ("/api/v1/orders", "support.agent1", None, ("total_amount",)),
    ("/api/v1/support/tickets", "support.agent1", None, ()),
    ("/api/v1/finance/invoices", "finance.analyst1", "sales.rep1",
     ("total_amount", "amount_paid", "outstanding")),
    ("/api/v1/finance/refunds", "finance.analyst1", "sales.rep1", ()),
    ("/api/v1/finance/credit-notes", "finance.analyst1", "sales.rep1", ()),
    ("/api/v1/escalations", "support.agent1", None, ()),
    ("/api/v1/audit-logs", "finance.manager1", "support.agent1", ()),
]


@pytest.mark.parametrize(("path", "reader", "refused", "money"), UI_READS,
                         ids=[r[0].removeprefix("/api/v1/") for r in UI_READS])
def test_every_list_the_dashboard_reads(client: TestClient, db: Session, path: str, reader: str,
                                        refused: str | None, money: tuple[str, ...]) -> None:
    response = client.get(path, headers=auth(db, reader))
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"items", "next_cursor"}
    for item in body["items"]:
        for field in money:
            assert MONEY.match(item[field]), (field, item[field])   # a string, never a float
    if refused:
        assert client.get(path, headers=auth(db, refused)).status_code == 403
    assert client.get(path).status_code == 401


def test_seeded_rows_are_listed_newest_first(client: TestClient, db: Session) -> None:
    invoices = client.get("/api/v1/finance/invoices",
                          headers=auth(db, "finance.analyst1")).json()["items"]
    numbers = [i["invoice_number"] for i in invoices]
    assert numbers[:2] == ["INV-1008", "INV-1007"] and "INV-1001" in numbers
    inv_1004 = next(i for i in invoices if i["invoice_number"] == "INV-1004")
    assert (inv_1004["amount_paid"], inv_1004["company"]) == ("50000.00", "Bharat Retail Solutions")
    assert inv_1004["outstanding"] == "56200.00"


def test_keyset_pages_walk_every_row_once(client: TestClient, db: Session) -> None:
    headers, seen, cursor = auth(db, "support.agent1"), [], None
    while True:
        params: dict[str, Any] = {"limit": 3, **({"cursor": cursor} if cursor else {})}
        page = client.get("/api/v1/orders", headers=headers, params=params).json()
        seen += [o["order_number"] for o in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 8 and seen[0] == "ORD-1008"


def test_a_bad_cursor_is_a_validation_error(client: TestClient, db: Session) -> None:
    response = client.get("/api/v1/orders?cursor=abc", headers=auth(db, "support.agent1"))
    assert response.status_code == 400 and response.json()["code"] == "VALIDATION_ERROR"


def test_runs_are_private_to_their_requester_unless_auditor(client: TestClient,
                                                           db: Session) -> None:
    agent = auth(db, "support.agent1")
    created = client.post("/api/v1/workflow-runs", headers=agent,
                          json={"request_text": "ORD-1001: one scanner kit cracked, refund please"})
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    assert run_id in [r["id"] for r in client.get("/api/v1/workflow-runs",
                                                   headers=agent).json()["items"]]
    other = client.get("/api/v1/workflow-runs", headers=auth(db, "sales.rep1")).json()["items"]
    assert run_id not in [r["id"] for r in other]
    auditor = client.get("/api/v1/workflow-runs", headers=auth(db, "finance.manager1")).json()
    assert run_id in [r["id"] for r in auditor["items"]]
    detail = client.get(f"/api/v1/workflow-runs/{run_id}", headers=agent).json()
    assert {"steps", "tool_executions", "approvals", "escalations"} <= set(detail)


def test_run_list_pages_by_time_and_id(client: TestClient, db: Session) -> None:
    agent = auth(db, "support.agent1")
    for text in ("Something arrived damaged", "Can you help me?", "Need help with an order"):
        client.post("/api/v1/workflow-runs", headers=agent, json={"request_text": text})
    first = client.get("/api/v1/workflow-runs?limit=2", headers=agent).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    rest = client.get("/api/v1/workflow-runs", headers=agent,
                      params={"limit": 2, "cursor": first["next_cursor"]}).json()
    ids = [r["id"] for r in first["items"]] + [r["id"] for r in rest["items"]]
    assert len(ids) == len(set(ids)) >= 3


def test_benchmark_reports_are_listed_and_readable(client: TestClient, db: Session) -> None:
    headers = auth(db, "sales.rep1")
    reports = client.get("/api/v1/benchmark/reports", headers=headers).json()
    by_id = {r["id"]: r for r in reports}
    c = by_id["20261121-1151-C-heldout"]
    assert (c["kind"], c["config"], c["tsr"]["successes"], c["partially_consumed"]) == (
        "run", "C", 318, False)
    assert by_id["20261118-1939-A-heldout"]["partially_consumed"] is True
    assert by_id["20261121-1500-compare-ABC-heldout"]["kind"] == "comparison"
    detail = client.get("/api/v1/benchmark/reports/20261121-1151-C-heldout",
                        headers=headers).json()
    assert len(detail["runs"]) == 363 and detail["metrics"]["uca"] == 0
    comparison = client.get("/api/v1/benchmark/reports/20261121-1500-compare-ABC-heldout",
                            headers=headers).json()
    assert comparison["comparison"]["beats_c"]["B"] == ["SUP-022"]


@pytest.mark.parametrize("report_id", ["../../pyproject", "heldout_declarations", "nope"])
def test_only_listed_reports_can_be_read(client: TestClient, db: Session,
                                         report_id: str) -> None:
    response = client.get(f"/api/v1/benchmark/reports/{report_id}",
                          headers=auth(db, "sales.rep1"))
    assert response.status_code == 404


def test_the_openapi_document_types_every_dashboard_read(client: TestClient) -> None:
    """Generated TypeScript is only as good as the schema: no dashboard read may be untyped."""
    paths = client.get("/openapi.json").json()["paths"]
    for path, *_ in UI_READS:
        schema = paths[path]["get"]["responses"]["200"]["content"][
            "application/json"]["schema"]
        assert schema.get("$ref", "").startswith("#/components/schemas/Page"), (path, schema)
    for path in ("/api/v1/workflow-runs/{run_id}", "/api/v1/approvals",
                 "/api/v1/benchmark/reports/{report_id}"):
        schema = paths[path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        assert schema != {}, path


def test_a_frozen_clock_is_dev_only_and_used_by_the_api(settings: Any, db: Session) -> None:
    import datetime as dt

    from app.api.deps import get_session, get_unit_session
    from app.core.config import Settings
    from app.main import create_app

    frozen = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)
    base = settings.model_dump()
    with pytest.raises(ValueError, match="dev/test only"):
        Settings(**{**base, "env": "prod", "payout_mode": "manual", "mfa_key": "m" * 40,
                    "frozen_now": frozen})
    with pytest.raises(ValueError, match="timezone"):
        Settings(**{**base, "frozen_now": frozen.replace(tzinfo=None)})
    app = create_app(Settings(**{**base, "frozen_now": frozen}))
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_unit_session] = lambda: db
    with TestClient(app) as c:
        run = c.post("/api/v1/workflow-runs", headers=auth(db, "support.agent1"), json={
            "request_text": "ORD-1001: one scanner kit cracked, refund please"}).json()
        issued = c.post("/api/v1/auth/dev-token", json={"email": "sales.rep1@flowops.local"})
        me = c.get("/api/v1/me", headers={
            "Authorization": f"Bearer {issued.json()['access_token']}"})
    # Tokens use the real clock: one issued while the business clock is frozen still works.
    assert me.status_code == 200, me.text
    assert run["started_at"].startswith("2026-10-20")       # the frozen day, not today
    assert run["status"] == "awaiting_approval"              # inside the seed's return window
