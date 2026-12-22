"""Phase 10 audit: every API route's authentication and authorization, checked against a table.

``ROUTES`` classifies every operation in the OpenAPI document. ``test_every_route_is_classified``
fails when a route is added without a decision here, so nothing ships unreviewed. Each classified
route must refuse a request without a token (401) and with a garbage token (401), and where a role
lacks the permission, that role must be refused (403) with a request that is otherwise valid.
"""

import uuid
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.security import create_access_token
from app.models import User

PUBLIC = {("GET", "/healthz"), ("GET", "/readyz"), ("POST", "/api/v1/auth/dev-token"),
          ("GET", "/api/v1/auth/config"), ("POST", "/api/v1/auth/login"),
          # forgot password: enumeration-safe, rate-limited per IP and account (test_password_reset)
          ("POST", "/api/v1/auth/password-reset/request"),
          ("POST", "/api/v1/auth/password-reset/confirm"),
          # second sign-in step: needs a signed ticket from a correct password (test_mfa)
          ("POST", "/api/v1/auth/mfa/verify"),
          # the website form: 404 unless switched on, limited per IP and per day (test_enquiries)
          ("GET", "/api/v1/public/catalog"), ("POST", "/api/v1/public/enquiries"),
          # the public demo's one-click guest: 404 unless demo mode is on (test_demo)
          ("POST", "/api/v1/auth/guest")}
ANY_UUID = str(uuid.uuid4())


@dataclass(frozen=True)
class Rule:
    """How a route is protected. ``refused`` is a role that must get 403 (None: every staff role
    may call it, e.g. lists filtered per user, or reads every role is granted)."""

    url: str
    refused: str | None
    body: dict[str, Any] = field(default_factory=dict)
    why: str = ""


ROUTES: dict[tuple[str, str], Rule] = {
    ("GET", "/api/v1/me"): Rule("/api/v1/me", None, why="own identity"),
    ("POST", "/api/v1/auth/change-password"): Rule(
        "/api/v1/auth/change-password", None,
        {"current_password": "x", "new_password": "a long new passphrase"}, why="own password"),
    ("POST", "/api/v1/auth/logout"): Rule("/api/v1/auth/logout", None, why="own sessions"),
    ("GET", "/api/v1/auth/mfa"): Rule("/api/v1/auth/mfa", None, why="own two-step sign-in"),
    ("POST", "/api/v1/auth/mfa/setup"): Rule("/api/v1/auth/mfa/setup", None,
                                             why="own two-step sign-in"),
    ("POST", "/api/v1/auth/mfa/confirm"): Rule("/api/v1/auth/mfa/confirm", None,
                                               {"code": "000000"}, why="own two-step sign-in"),
    ("POST", "/api/v1/auth/mfa/recovery-codes"): Rule(
        "/api/v1/auth/mfa/recovery-codes", None, {"code": "000000"},
        why="own two-step sign-in"),
    ("POST", "/api/v1/auth/mfa/disable"): Rule("/api/v1/auth/mfa/disable", None,
                                               {"code": "000000"}, why="own two-step sign-in"),
    ("GET", "/api/v1/admin/users"): Rule("/api/v1/admin/users", "finance.manager1"),
    ("POST", "/api/v1/admin/users"): Rule(
        "/api/v1/admin/users", "finance.manager1",
        {"email": "rs@acme.example", "display_name": "R S", "role": "sales_rep",
         "temporary_password": "temporary passphrase 9"}),
    ("PATCH", "/api/v1/admin/users/{user_id}"): Rule(
        "/api/v1/admin/users/2", "finance.manager1", {"display_name": "Renamed"}),
    ("POST", "/api/v1/admin/users/{user_id}/reset-password"): Rule(
        "/api/v1/admin/users/2/reset-password", "finance.manager1",
        {"temporary_password": "temporary passphrase 9"}),
    ("POST", "/api/v1/admin/users/{user_id}/unlock"): Rule(
        "/api/v1/admin/users/2/unlock", "finance.manager1"),
    ("POST", "/api/v1/admin/users/{user_id}/reset-mfa"): Rule(
        "/api/v1/admin/users/2/reset-mfa", "finance.manager1"),
    ("POST", "/api/v1/contacts/{contact_id}/erase"): Rule(
        "/api/v1/contacts/1/erase", "sales.manager1",
        {"reason": "DPDP request", "confirm_name": "nobody"}, why="admins only (user.manage)"),
    ("GET", "/api/v1/workflow-runs"): Rule("/api/v1/workflow-runs", None,
                                           why="filtered to own runs unless audit.read"),
    ("POST", "/api/v1/workflow-runs"): Rule("/api/v1/workflow-runs", None,
                                            {"request_text": "hello"},
                                            why="tools enforce permissions inside the run"),
    ("GET", "/api/v1/workflow-runs/{run_id}"): Rule(f"/api/v1/workflow-runs/{ANY_UUID}", None,
                                                    why="requester or auditor (tested below)"),
    ("GET", "/api/v1/approvals"): Rule("/api/v1/approvals", None,
                                       why="filtered to approvals the role may decide"),
    ("GET", "/api/v1/approvals/{approval_id}"): Rule(f"/api/v1/approvals/{ANY_UUID}", None,
                                                     why="requester, decider role or auditor "
                                                         "(tested below)"),
    ("POST", "/api/v1/approvals/{approval_id}/decision"): Rule(
        f"/api/v1/approvals/{ANY_UUID}/decision", None, {"decision": "approve"},
        why="decider role checked by the approval service (tested in test_bypass.py)"),
    ("GET", "/api/v1/audit-logs"): Rule("/api/v1/audit-logs", "support.agent1"),
    ("GET", "/api/v1/audit-logs/verify"): Rule("/api/v1/audit-logs/verify", "support.agent1"),
    ("GET", "/api/v1/metrics/summary"): Rule("/api/v1/metrics/summary", "support.agent1"),
    ("GET", "/api/v1/benchmark/reports"): Rule("/api/v1/benchmark/reports", None,
                                               why="stored reports, no business data"),
    ("GET", "/api/v1/benchmark/reports/{report_id}"): Rule(
        "/api/v1/benchmark/reports/20261121-1151-C-heldout", None),
    ("GET", "/api/v1/escalations"): Rule("/api/v1/escalations", None,
                                         why="any domain read permission; every staff role"),
    ("POST", "/api/v1/escalations/{escalation_id}/acknowledge"): Rule(
        "/api/v1/escalations/1/acknowledge", None,
        why="every staff role has escalation.acknowledge; the queue check is in the tool "
            "(tested in test_escalation_resolution.py)"),
    ("POST", "/api/v1/escalations/{escalation_id}/resolve"): Rule(
        "/api/v1/escalations/1/resolve", None,
        {"outcome": "handled", "resolution_note": "checked and fixed"},
        why="queue member or escalation.resolve (tested in test_escalation_resolution.py)"),
    ("GET", "/api/v1/sales/leads"): Rule("/api/v1/sales/leads", None, why="all staff: sales.read"),
    ("GET", "/api/v1/sales/enquiries"): Rule("/api/v1/sales/enquiries", "support.agent1",
                                             why="visitors' details: enquiry.read"),
    ("GET", "/api/v1/sales/enquiries/{reference}"): Rule(
        "/api/v1/sales/enquiries/ENQ-0000-0000", "support.agent1"),
    ("POST", "/api/v1/sales/enquiries/{reference}/decision"): Rule(
        "/api/v1/sales/enquiries/ENQ-0000-0000/decision", "support.agent1",
        {"decision": "close"}),
    ("POST", "/api/v1/sales/enquiries/{reference}/erase"): Rule(
        "/api/v1/sales/enquiries/ENQ-0000-0000/erase", "sales.manager1",
        {"reason": "DPDP request"}, why="admins only (user.manage)"),
    ("GET", "/api/v1/sales/opportunities"): Rule("/api/v1/sales/opportunities", None),
    ("GET", "/api/v1/sales/quotes"): Rule("/api/v1/sales/quotes", None),
    ("GET", "/api/v1/orders"): Rule("/api/v1/orders", None, why="all staff: orders.read"),
    ("GET", "/api/v1/support/tickets"): Rule("/api/v1/support/tickets", None),
    ("GET", "/api/v1/finance/invoices"): Rule("/api/v1/finance/invoices", "sales.rep1"),
    ("GET", "/api/v1/admin/system"): Rule("/api/v1/admin/system", "finance.manager1"),
    ("GET", "/api/v1/finance/refunds"): Rule("/api/v1/finance/refunds", "sales.rep1"),
    ("GET", "/api/v1/finance/refunds/{refund_number}"): Rule(
        "/api/v1/finance/refunds/RF-1001", "sales.rep1"),
    ("GET", "/api/v1/finance/credit-notes"): Rule("/api/v1/finance/credit-notes", "sales.rep1"),
    ("POST", "/api/v1/sales/leads"): Rule("/api/v1/sales/leads", "support.agent1",
                                          {"company_name": "Acme Widgets",
                                           "product_sku": "FS-STD"}),
    ("POST", "/api/v1/sales/quotes/{quote_number}/accept"): Rule(
        "/api/v1/sales/quotes/QT-1001/accept", "support.agent1"),
    ("POST", "/api/v1/support/tickets"): Rule(
        "/api/v1/support/tickets", "finance.analyst1",
        {"channel": "portal", "subject": "Printer jams", "description": "jams daily"}),
    ("POST", "/api/v1/orders/{order_number}/ship"): Rule(
        "/api/v1/orders/ORD-1002/ship", "finance.analyst1"),
    ("POST", "/api/v1/orders/{order_number}/deliver"): Rule(
        "/api/v1/orders/ORD-1002/deliver", "finance.analyst1", {"delivered_on": "2026-10-19"}),
    ("POST", "/api/v1/finance/payments"): Rule(
        "/api/v1/finance/payments", "support.agent1",
        {"payment_reference": "SEC-PAY-12345", "amount": "10.00",
         "received_at": "2026-10-20T10:00:00+00:00", "payer_name": "x", "method": "upi"}),
    ("POST", "/api/v1/finance/refunds"): Rule(
        "/api/v1/finance/refunds", "sales.rep1",
        {"invoice_number": "INV-1001", "amount": "10.00", "reason_code": "damaged_item"}),
    ("POST", "/api/v1/finance/refunds/{refund_number}/process"): Rule(
        "/api/v1/finance/refunds/RF-1001/process", "sales.rep1"),
    ("POST", "/api/v1/finance/refunds/{refund_number}/settle"): Rule(
        "/api/v1/finance/refunds/RF-1001/settle", "sales.rep1"),
    ("POST", "/api/v1/finance/refunds/{refund_number}/payout"): Rule(
        "/api/v1/finance/refunds/RF-1001/payout", "sales.rep1",
        {"reference": "HDFCN52026102012345678", "method": "neft", "amount": "10.00",
         "paid_on": "2026-10-20"}),
    ("POST", "/api/v1/finance/refunds/{refund_number}/payout/correction"): Rule(
        "/api/v1/finance/refunds/RF-1001/payout/correction", "finance.analyst1",
        {"reference": "HDFCN52026102012345678", "reason": "digits swapped"}),
    # --- Phase 11: master data, search, details, the guided sales pipeline -----------------------
    ("GET", "/api/v1/catalog/products"): Rule("/api/v1/catalog/products", None,
                                              why="all staff: sales.read"),
    ("POST", "/api/v1/catalog/products"): Rule(
        "/api/v1/catalog/products", "sales.rep1",
        {"sku": "SEC-001", "name": "Security test", "unit_price": "10.00"}),
    ("PATCH", "/api/v1/catalog/products/{sku}"): Rule(
        "/api/v1/catalog/products/HW-SCN", "sales.rep1", {"name": "Renamed scanner"}),
    ("POST", "/api/v1/catalog/products/import/preview"): Rule(
        "/api/v1/catalog/products/import/preview", "sales.rep1",
        {"csv": "sku,name,unit_price\nSEC-1,x y,1\n"}),
    ("POST", "/api/v1/catalog/products/import"): Rule(
        "/api/v1/catalog/products/import", "sales.rep1",
        {"csv": "sku,name,unit_price\nSEC-1,x y,1\n"}),
    ("GET", "/api/v1/companies"): Rule("/api/v1/companies", None, why="all staff: sales.read"),
    ("GET", "/api/v1/companies/{company_id}"): Rule(
        "/api/v1/companies/1", None, why="sales.read; finance/support parts per permission"),
    ("POST", "/api/v1/companies"): Rule("/api/v1/companies", "support.agent1",
                                        {"name": "Security Test Company"}),
    ("PATCH", "/api/v1/companies/{company_id}"): Rule(
        "/api/v1/companies/1", "support.agent1", {"industry": "Testing"}),
    ("POST", "/api/v1/companies/{company_id}/contacts"): Rule(
        "/api/v1/companies/1/contacts", "support.agent1",
        {"full_name": "Sec Test", "email": "sec.test@security.example"}),
    ("PATCH", "/api/v1/contacts/{contact_id}"): Rule(
        "/api/v1/contacts/1", "support.agent1", {"full_name": "Renamed Person"}),
    ("POST", "/api/v1/companies/{company_id}/customer"): Rule(
        "/api/v1/companies/1/customer", "support.agent1"),
    ("PATCH", "/api/v1/customers/{customer_number}"): Rule(
        "/api/v1/customers/CUST-1001", "support.agent1", {"billing_contact_id": 1}),
    ("POST", "/api/v1/companies/import/preview"): Rule(
        "/api/v1/companies/import/preview", "support.agent1",
        {"csv": "company_name\nSecurity Test Company\n"}),
    ("POST", "/api/v1/companies/import"): Rule(
        "/api/v1/companies/import", "support.agent1",
        {"csv": "company_name\nSecurity Test Company\n"}),
    ("POST", "/api/v1/finance/invoices/import/preview"): Rule(
        "/api/v1/finance/invoices/import/preview", "finance.analyst1",
        {"csv": "external_number,customer,issue_date,total\nX1,Nobody,2026-10-01,10\n"},
        why="customer.credit: finance managers and admins"),
    ("POST", "/api/v1/finance/invoices/import"): Rule(
        "/api/v1/finance/invoices/import", "finance.analyst1",
        {"csv": "external_number,customer,issue_date,total\nX1,Nobody,2026-10-01,10\n"},
        why="customer.credit: finance managers and admins"),
    ("GET", "/api/v1/search"): Rule("/api/v1/search?q=ord", None,
                                    why="results filtered per read permission"),
    ("GET", "/api/v1/sales/quotes/{quote_number}"): Rule("/api/v1/sales/quotes/QT-1001", None),
    ("GET", "/api/v1/orders/{order_number}"): Rule("/api/v1/orders/ORD-1001", None),
    ("POST", "/api/v1/sales/leads/{lead_id}/qualify"): Rule(
        "/api/v1/sales/leads/1/qualify", "support.agent1"),
    ("POST", "/api/v1/sales/leads/{lead_id}/opportunity"): Rule(
        "/api/v1/sales/leads/1/opportunity", "support.agent1"),
    ("POST", "/api/v1/sales/opportunities/{opportunity_id}/quotes"): Rule(
        "/api/v1/sales/opportunities/1/quotes", "support.agent1",
        {"lines": [{"product_sku": "FS-STD", "quantity": 1}]}),
    ("POST", "/api/v1/sales/quotes/{quote_number}/issue"): Rule(
        "/api/v1/sales/quotes/QT-1001/issue", "support.agent1"),
    ("POST", "/api/v1/orders/{order_number}/invoice"): Rule(
        "/api/v1/orders/ORD-1001/invoice", "sales.rep1"),
}


def auth(db: Session, who: str) -> dict[str, str]:
    user = db.scalar(select(User).where(User.email == f"{who}@flowops.local"))
    assert user is not None
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=get_settings(), clock=SystemClock())
    return {"Authorization": f"Bearer {token}"}


def call(client: TestClient, method: str, rule: Rule, headers: dict[str, str]) -> Any:
    return client.request(method, rule.url, headers=headers,
                          json=rule.body if method in ("POST", "PATCH") else None)


def test_every_route_is_classified(client: TestClient) -> None:
    operations = {(m.upper(), p) for p, ops in client.get("/openapi.json").json()["paths"].items()
                  for m in ops}
    unclassified = operations - PUBLIC - set(ROUTES)
    assert not unclassified, f"classify these routes in test_route_security.ROUTES: {unclassified}"
    assert not set(ROUTES) - operations, "ROUTES lists routes that no longer exist"


@pytest.mark.parametrize(("method", "path"), sorted(ROUTES), ids=lambda x: str(x))
def test_no_token_or_a_bad_token_is_refused(client: TestClient, method: str, path: str) -> None:
    rule = ROUTES[(method, path)]
    assert call(client, method, rule, {}).status_code == 401
    assert call(client, method, rule, {"Authorization": "Bearer not.a.jwt"}).status_code == 401


@pytest.mark.parametrize(("method", "path"), sorted(k for k, r in ROUTES.items() if r.refused),
                         ids=lambda x: str(x))
def test_a_role_without_the_permission_is_refused(client: TestClient, db: Session, method: str,
                                                  path: str) -> None:
    rule = ROUTES[(method, path)]
    assert rule.refused is not None
    response = call(client, method, rule, auth(db, rule.refused))
    assert response.status_code == 403, response.text


def _refund_approval(client: TestClient, db: Session) -> dict[str, Any]:
    """A pending ₹14,160 refund approval requested by support.agent1 (frozen-clock app)."""
    import datetime as dt

    from app.api.deps import get_clock
    from app.core.clock import FrozenClock
    client.app.dependency_overrides[get_clock] = (  # type: ignore[attr-defined]
        lambda: FrozenClock(dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)))
    run = client.post("/api/v1/workflow-runs", headers=auth(db, "support.agent1"),
                      json={"request_text": "ORD-1001: one scanner kit cracked, refund please"})
    assert run.json()["status"] == "awaiting_approval", run.text
    pending = client.get("/api/v1/approvals", headers=auth(db, "finance.manager1")).json()
    return next(a for a in pending if a["requested_by_run_id"] == run.json()["id"])


@pytest.mark.parametrize(("who", "status"), [
    ("support.agent1", 200),        # the requester
    ("finance.manager1", 200),      # may decide it (and is an auditor)
    ("sales.manager1", 200),        # auditor (audit.read)
    ("sales.rep1", 403),            # unrelated: may neither decide nor audit
    ("finance.analyst1", 403),      # finance, but cannot approve refunds
])
def test_an_approval_is_visible_only_to_requester_decider_or_auditor(
        client: TestClient, db: Session, who: str, status: int) -> None:
    approval = _refund_approval(client, db)
    response = client.get(f"/api/v1/approvals/{approval['id']}", headers=auth(db, who))
    assert response.status_code == status, response.text


def test_a_run_is_visible_only_to_its_requester_or_an_auditor(client: TestClient,
                                                              db: Session) -> None:
    run = client.post("/api/v1/workflow-runs", headers=auth(db, "support.agent1"),
                      json={"request_text": "Can you help me?"}).json()
    url = f"/api/v1/workflow-runs/{run['id']}"
    assert client.get(url, headers=auth(db, "support.agent1")).status_code == 200
    assert client.get(url, headers=auth(db, "finance.manager1")).status_code == 200
    assert client.get(url, headers=auth(db, "sales.rep1")).status_code == 403
