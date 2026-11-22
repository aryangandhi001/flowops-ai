"""Phase 11 (gap P1): master data through the API, and a sale on a catalog the business created.

Products, companies, contacts and customers are written by human-only tools through the
ToolExecutor, so every write is authorized, idempotent, verified and in the audit chain. Imports
are all-or-nothing. The last test sells a product that did not exist in the seed, with a
real-world SKU, from lead to invoice, using only the guided endpoints (no free text, no model).
"""

import re
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import csv_import
from app.audit.chain import verify_chain
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.errors import ValidationFailedError
from app.core.security import create_access_token
from app.models import AuditLog, Company, Contact, Customer, Product, QuoteLine, User

API = "/api/v1"
ADMIN, REP, MANAGER, AGENT, ANALYST, FIN_MANAGER = (
    "admin", "sales.rep1", "sales.manager1", "support.agent1", "finance.analyst1",
    "finance.manager1")


def _auth(db: Session, who: str, key: str | None = None) -> dict[str, str]:
    user = db.scalars(select(User).where(User.email == f"{who}@flowops.local")).one()
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=get_settings(), clock=SystemClock())
    return {"Authorization": f"Bearer {token}"} | ({"Idempotency-Key": key} if key else {})


def _post(client: TestClient, db: Session, who: str, path: str, body: dict[str, Any] | None = None,
          key: str | None = None) -> Any:
    return client.post(API + path, json=body or {}, headers=_auth(db, who, key))


def _patch(client: TestClient, db: Session, who: str, path: str, body: dict[str, Any]) -> Any:
    return client.patch(API + path, json=body, headers=_auth(db, who))


def _get(client: TestClient, db: Session, who: str, path: str, **params: Any) -> Any:
    return client.get(API + path, params=params, headers=_auth(db, who))


PRINTER = {"sku": "PRN-4000-BLK", "name": "Laser Printer 4000 (black)", "unit_price": "18500.00",
           "is_physical": True}


# --- products -----------------------------------------------------------------------------------

def test_a_sales_manager_adds_a_product_with_a_real_world_sku(client: TestClient,
                                                              db: Session) -> None:
    r = _post(client, db, MANAGER, "/catalog/products", PRINTER)
    assert r.status_code == 201, r.text
    assert r.json()["result"] == {**PRINTER, "is_active": True}
    listed = _get(client, db, REP, "/catalog/products", q="4000").json()["items"]
    assert [p["sku"] for p in listed] == ["PRN-4000-BLK"]
    assert listed[0]["unit_price"] == "18500.00"


@pytest.mark.parametrize("who", [REP, AGENT, ANALYST, FIN_MANAGER])
def test_only_catalog_managers_change_the_catalog(client: TestClient, db: Session,
                                                  who: str) -> None:
    r = _post(client, db, who, "/catalog/products", PRINTER)
    assert r.status_code == 403, r.text
    assert r.json()["status"] == "unauthorized"
    assert db.scalar(select(Product).where(Product.sku == PRINTER["sku"])) is None


def test_a_duplicate_sku_is_refused(client: TestClient, db: Session) -> None:
    r = _post(client, db, MANAGER, "/catalog/products", {**PRINTER, "sku": "HW-SCN"})
    assert r.status_code == 409 and r.json()["error_code"] == "DUPLICATE_RECORD"


def test_a_badly_formed_sku_fails_validation(client: TestClient, db: Session) -> None:
    for sku in ("prn-4000", "-PRN", "P", "PRN 4000"):
        r = _post(client, db, MANAGER, "/catalog/products", {**PRINTER, "sku": sku})
        assert r.status_code == 400, (sku, r.text)


def test_a_price_change_applies_to_new_quotes_only(client: TestClient, db: Session) -> None:
    licence = db.scalars(select(Product).where(Product.sku == "FS-STD")).one()
    before = {line.id: line.unit_price for line in
              db.scalars(select(QuoteLine).where(QuoteLine.product_id == licence.id))}
    assert before, "the seed quotes FS-STD (QT-1001)"
    r = _patch(client, db, MANAGER, "/catalog/products/FS-STD", {"unit_price": "4999.00"})
    assert r.status_code == 201, r.text
    assert r.json()["result"]["changes"] == {"unit_price": ["4500.00", "4999.00"]}
    db.expire_all()
    after = {line.id: line.unit_price for line in
             db.scalars(select(QuoteLine).where(QuoteLine.product_id == licence.id))}
    assert after == before                       # lines keep the price they were quoted at


def test_an_edit_that_changes_nothing_is_refused(client: TestClient, db: Session) -> None:
    r = _patch(client, db, MANAGER, "/catalog/products/HW-SCN", {"unit_price": "12000.00"})
    assert r.status_code == 400 and "nothing to change" in r.json()["detail"]


def test_a_deactivated_product_cannot_be_quoted_or_led(client: TestClient, db: Session) -> None:
    assert _patch(client, db, MANAGER, "/catalog/products/HW-PRN",
                  {"is_active": False}).status_code == 201
    r = _post(client, db, REP, "/sales/leads", {"company_name": "Orion Logistics",
                                                 "product_sku": "HW-PRN"})
    assert r.status_code == 404, r.text


# --- companies, contacts, customers -------------------------------------------------------------

def test_a_rep_adds_a_company_a_contact_and_makes_it_a_customer(client: TestClient,
                                                                db: Session) -> None:
    r = _post(client, db, REP, "/companies", {"name": "Kaveri Textiles Pvt Ltd",
                                              "domain": "KaveriTextiles.example",
                                              "industry": "Textiles"})
    assert r.status_code == 201, r.text
    company_id = r.json()["result"]["company_id"]
    assert r.json()["result"]["domain"] == "kaveritextiles.example"
    r = _post(client, db, REP, f"/companies/{company_id}/contacts",
              {"full_name": "Meera Iyer", "email": "Meera@KaveriTextiles.example",
               "phone": "+91 98450 00000", "title": "Purchase head"})
    assert r.status_code == 201, r.text
    contact_id = r.json()["result"]["contact_id"]
    r = _post(client, db, REP, f"/companies/{company_id}/customer",
              {"billing_contact_id": contact_id})
    assert r.status_code == 201, r.text
    customer = db.scalars(select(Customer).where(Customer.company_id == company_id)).one()
    assert customer.payment_terms_days == 30 and customer.billing_contact_id == contact_id
    assert r.json()["result"]["customer_number"] == customer.customer_number

    detail = _get(client, db, REP, f"/companies/{company_id}").json()
    assert detail["customer"]["customer_number"] == customer.customer_number
    assert [c["email"] for c in detail["contacts"]] == ["meera@kaveritextiles.example"]
    assert detail["invoices"] == []              # the rep has no finance.read: never filled


def test_exact_and_similar_company_names(client: TestClient, db: Session) -> None:
    r = _post(client, db, REP, "/companies", {"name": "orion logistics ltd."})
    assert r.status_code == 409 and r.json()["error_code"] == "DUPLICATE_RECORD"
    r = _post(client, db, REP, "/companies", {"name": "Orion Logistic Services"})
    assert r.status_code == 409 and r.json()["error_code"] == "POSSIBLE_DUPLICATE", r.text
    r = _post(client, db, REP, "/companies", {"name": "Orion Logistic Services",
                                              "allow_similar": True})
    assert r.status_code == 201, r.text


def test_a_contact_email_is_unique(client: TestClient, db: Session) -> None:
    existing = db.scalars(select(Contact)).first()
    assert existing is not None
    r = _post(client, db, REP, f"/companies/{existing.company_id}/contacts",
              {"full_name": "Someone Else", "email": existing.email.upper()})
    assert r.status_code == 409 and r.json()["error_code"] == "DUPLICATE_RECORD"


def test_payment_terms_other_than_the_default_need_customer_credit(client: TestClient,
                                                                  db: Session) -> None:
    company = _post(client, db, REP, "/companies", {"name": "Godavari Paper Mills"}).json()
    company_id = company["result"]["company_id"]
    r = _post(client, db, REP, f"/companies/{company_id}/customer", {"payment_terms_days": 60})
    assert r.status_code == 403 and "customer.credit" in r.json()["detail"], r.text
    r = _post(client, db, FIN_MANAGER, f"/companies/{company_id}/customer",
              {"payment_terms_days": 60})
    assert r.status_code == 201, r.text
    number = r.json()["result"]["customer_number"]
    r = _post(client, db, REP, f"/companies/{company_id}/customer", {})
    assert r.status_code == 409, r.text                     # one customer per company
    assert _patch(client, db, ANALYST, f"/customers/{number}",
                  {"credit_hold": True}).status_code == 403
    r = _patch(client, db, FIN_MANAGER, f"/customers/{number}", {"credit_hold": True})
    assert r.status_code == 201 and r.json()["result"]["changes"] == {"credit_hold": [False, True]}


def test_support_agents_cannot_edit_accounts(client: TestClient, db: Session) -> None:
    assert _post(client, db, AGENT, "/companies", {"name": "Tapti Motors"}).status_code == 403


def test_master_data_writes_are_in_the_audit_chain(client: TestClient, db: Session) -> None:
    _post(client, db, MANAGER, "/catalog/products", PRINTER)
    _patch(client, db, MANAGER, f"/catalog/products/{PRINTER['sku']}", {"unit_price": "17999.00"})
    rows = db.scalars(select(AuditLog).where(AuditLog.entity_type == "product")
                      .order_by(AuditLog.id)).all()
    assert [r.action for r in rows[-2:]] == ["tool.create_product", "tool.update_product"]
    assert verify_chain(db).ok


def test_a_direct_action_with_the_same_idempotency_key_is_replayed(client: TestClient,
                                                                   db: Session) -> None:
    first = _post(client, db, MANAGER, "/catalog/products", PRINTER, key="add-printer-1")
    again = _post(client, db, MANAGER, "/catalog/products", PRINTER, key="add-printer-1")
    assert first.status_code == 201 and again.status_code == 200
    assert again.headers["Idempotent-Replayed"] == "true"
    assert db.scalars(select(Product).where(Product.sku == PRINTER["sku"])).all().__len__() == 1


# --- imports ------------------------------------------------------------------------------------

PRODUCTS_CSV = """﻿Item Code;Product Name;Price;Physical
SCN-2000;Handheld Scanner 2000;14500;yes
LIC-ANNUAL;Annual support licence;6000.50;no
"""


def test_product_import_preview_then_commit(client: TestClient, db: Session) -> None:
    preview = _post(client, db, MANAGER, "/catalog/products/import/preview",
                    {"csv": PRODUCTS_CSV})
    assert preview.status_code == 200, preview.text
    assert preview.json() | {"summary": None} == {"kind": "products", "rows": 2, "valid": 2,
                                                  "problems": [], "summary": None}
    assert db.scalar(select(Product).where(Product.sku == "SCN-2000")) is None   # nothing written
    r = _post(client, db, MANAGER, "/catalog/products/import", {"csv": PRODUCTS_CSV})
    assert r.status_code == 201, r.text
    assert r.json()["result"]["skus"] == ["SCN-2000", "LIC-ANNUAL"]
    licence = db.scalars(select(Product).where(Product.sku == "LIC-ANNUAL")).one()
    assert licence.unit_price == Decimal("6000.50") and licence.is_physical is False


def test_a_product_import_with_one_bad_row_writes_nothing(client: TestClient,
                                                          db: Session) -> None:
    text = ("sku,name,unit_price\n"
            "NEW-ONE,Fine product,100\n"
            "HW-SCN,Already in the catalog,100\n"
            "NEW-ONE,Repeated in the file,100\n"
            "bad sku,Lower case,100\n"
            "NEW-TWO,No price,\n")
    preview = _post(client, db, MANAGER, "/catalog/products/import/preview", {"csv": text}).json()
    assert preview["valid"] == 1
    problems = {p["row"]: " ".join(p["errors"]) for p in preview["problems"]}
    assert "already exists" in problems[2] and "repeats row 1" in problems[3]
    assert "SKU must be" in problems[4] and "unit_price" in problems[5]
    r = _post(client, db, MANAGER, "/catalog/products/import", {"csv": text})
    assert r.status_code == 400, r.text
    assert len(r.json()["errors"]) == 4
    assert db.scalar(select(Product).where(Product.sku == "NEW-ONE")) is None


COMPANIES_CSV = (
    "Company,Website,Industry,Contact,Email,Phone,Designation,Is customer,Payment terms\n"
    "Narmada Agro Exports,narmadaagro.example,Agriculture,Ravi Patel,ravi@narmadaagro.example,"
    ",Owner,yes,30\n"
    "Narmada Agro Exports Pvt Ltd,,,Asha Patel,asha@narmadaagro.example,,Accounts,,\n"
    "Orion Logistics,,,New Person,new.person@orionlogistics.example,,,,\n")


def test_company_import_groups_contacts_and_attaches_to_existing_companies(
        client: TestClient, db: Session) -> None:
    preview = _post(client, db, REP, "/companies/import/preview", {"csv": COMPANIES_CSV}).json()
    assert preview["problems"] == [], preview
    assert preview["summary"] == {"companies_new": 1, "companies_existing": 1,
                                  "contacts_new": 3, "customers_new": 1}
    r = _post(client, db, REP, "/companies/import", {"csv": COMPANIES_CSV})
    assert r.status_code == 201, r.text
    narmada = db.scalars(select(Company).where(Company.domain == "narmadaagro.example")).one()
    contacts = db.scalars(select(Contact).where(Contact.company_id == narmada.id)
                          .order_by(Contact.id)).all()
    assert [c.full_name for c in contacts] == ["Ravi Patel", "Asha Patel"]
    customer = db.scalars(select(Customer).where(Customer.company_id == narmada.id)).one()
    assert customer.billing_contact_id == contacts[0].id
    orion = db.scalars(select(Company).where(Company.name == "Orion Logistics")).one()
    assert db.scalar(select(Contact).where(Contact.email == "new.person@orionlogistics.example")
                     ).company_id == orion.id       # type: ignore[union-attr]


def test_company_import_refuses_near_duplicates_and_unauthorized_terms(client: TestClient,
                                                                       db: Session) -> None:
    text = "company_name,customer,payment_terms_days\nOrion Logistic Services,yes,60\n"
    problems = _post(client, db, REP, "/companies/import/preview",
                     {"csv": text}).json()["problems"]
    errors = " ".join(problems[0]["errors"])
    assert "resembles existing 'Orion Logistics'" in errors and "customer.credit" in errors
    ok = _post(client, db, FIN_MANAGER, "/companies/import/preview",
               {"csv": text, "allow_similar": True}).json()
    assert ok["problems"] == []


def test_csv_parsing_messages_a_person_can_act_on() -> None:
    def parse(text: str) -> Any:
        return csv_import.parse(text, allowed=csv_import.PRODUCT_COLUMNS,
                                required=csv_import.PRODUCT_REQUIRED, max_rows=3)
    assert parse("SKU\tName\tUnit Price\nA1\tThing\t5\n\n") == [
        {"sku": "A1", "name": "Thing", "unit_price": "5"}]
    for text, message in [("", "empty"), ("sku,name,colour\n", "unknown column(s): colour"),
                          ("sku,name\nA1,x\n", "missing column(s): unit_price"),
                          ("sku,name,unit_price\nA1,x,1,2\n", "in quotes"),
                          ("sku,name,unit_price\n", "no rows"),
                          ("sku,name,unit_price\n" + "A1,x,1\n" * 4, "at most 3 rows")]:
        with pytest.raises(ValidationFailedError, match=re.escape(message)):
            parse(text)


# --- reads and search ---------------------------------------------------------------------------

def test_company_list_is_alphabetical_and_filters_customers(client: TestClient,
                                                            db: Session) -> None:
    first = _get(client, db, REP, "/companies", limit=3).json()
    names = [c["name"] for c in first["items"]]
    assert names == sorted(names, key=str.lower) and first["next_cursor"]
    second = _get(client, db, REP, "/companies", limit=3, cursor=first["next_cursor"]).json()
    assert not {c["id"] for c in first["items"]} & {c["id"] for c in second["items"]}
    customers = _get(client, db, REP, "/companies", customers_only=True, limit=200).json()
    assert customers["items"] and all(c["customer_number"] for c in customers["items"])


def test_search_respects_read_permissions(client: TestClient, db: Session) -> None:
    kinds = {h["kind"] for h in _get(client, db, FIN_MANAGER, "/search", q="10").json()}
    assert {"order", "invoice"} <= kinds
    rep_kinds = {h["kind"] for h in _get(client, db, REP, "/search", q="10").json()}
    assert "invoice" not in rep_kinds and "refund" not in rep_kinds
    hits = _get(client, db, REP, "/search", q="orion").json()
    assert any(h["kind"] == "company" and h["label"] == "Orion Logistics" for h in hits)


def test_lists_search_and_filter_by_status(client: TestClient, db: Session) -> None:
    orders = _get(client, db, REP, "/orders", q="orion").json()["items"]
    assert orders and all(o["company"] == "Orion Logistics" for o in orders)
    approved = _get(client, db, REP, "/sales/quotes", status="approved").json()["items"]
    assert approved and all(q["status"] == "approved" for q in approved)


def test_quote_and_order_details_carry_their_lines(client: TestClient, db: Session) -> None:
    quote = _get(client, db, REP, "/sales/quotes/QT-1001").json()
    assert quote["lines"] and quote["lines"][0]["product_sku"] == "FS-STD"
    assert _get(client, db, REP, "/sales/quotes/QT-9999").status_code == 404
    order_number = _get(client, db, REP, "/orders").json()["items"][0]["order_number"]
    order = _get(client, db, REP, f"/orders/{order_number}").json()
    assert order["lines"] and order["order_number"] == order_number


# --- a whole sale on a catalog the business created ---------------------------------------------

def test_a_sale_from_lead_to_invoice_with_guided_steps_only(client: TestClient,
                                                            db: Session) -> None:
    assert _post(client, db, MANAGER, "/catalog/products", PRINTER).status_code == 201
    lead = _post(client, db, REP, "/sales/leads", {
        "company_name": "Kaveri Textiles", "product_sku": PRINTER["sku"], "quantity": 4,
        "budget_amount": "70000.00", "contact_name": "Meera Iyer",
        "contact_email": "meera@kaveritextiles.example", "source": "phone"})
    assert lead.status_code == 201, lead.text
    lead_id = lead.json()["result"]["lead_id"]
    qualified = _post(client, db, REP, f"/sales/leads/{lead_id}/qualify")
    assert qualified.json()["result"]["status"] == "qualified", qualified.text
    opp = _post(client, db, REP, f"/sales/leads/{lead_id}/opportunity")
    assert opp.status_code == 201, opp.text
    opportunity_id = opp.json()["result"]["opportunity_id"]
    quote = _post(client, db, REP, f"/sales/opportunities/{opportunity_id}/quotes",
                  {"lines": [{"product_sku": PRINTER["sku"], "quantity": 4}]})
    assert quote.status_code == 201, quote.text
    number = quote.json()["result"]["quote_number"]
    detail = _get(client, db, REP, f"/sales/quotes/{number}").json()
    assert detail["lines"][0]["unit_price"] == "18500.00" and detail["subtotal"] == "74000.00"
    assert _post(client, db, REP, f"/sales/quotes/{number}/issue").status_code == 201
    accepted = _post(client, db, REP, f"/sales/quotes/{number}/accept")
    assert accepted.status_code == 201, accepted.text
    order_number = accepted.json()["result"]["order_number"]
    invoice = _post(client, db, ANALYST, f"/orders/{order_number}/invoice")
    assert invoice.status_code == 201, invoice.text
    order = _get(client, db, REP, f"/orders/{order_number}").json()
    assert order["quote_number"] == number and order["invoice_number"]
    assert verify_chain(db).ok


def test_approvals_name_the_requester_and_the_subject(client: TestClient, db: Session) -> None:
    """A 15 % discount (above the 10 % auto-approval limit) waits for a sales manager, who sees
    who asked and what it is about, not only ids."""
    assert _post(client, db, MANAGER, "/catalog/products", PRINTER).status_code == 201
    lead_id = _post(client, db, REP, "/sales/leads", {
        "company_name": "Kaveri Textiles", "product_sku": PRINTER["sku"], "quantity": 2,
        "budget_amount": "40000.00", "contact_email": "meera@kaveritextiles.example",
    }).json()["result"]["lead_id"]
    _post(client, db, REP, f"/sales/leads/{lead_id}/qualify")
    opportunity_id = _post(client, db, REP, f"/sales/leads/{lead_id}/opportunity"
                           ).json()["result"]["opportunity_id"]
    number = _post(client, db, REP, f"/sales/opportunities/{opportunity_id}/quotes",
                   {"lines": [{"product_sku": PRINTER["sku"], "quantity": 2}],
                    "discount_pct": "15"}).json()["result"]["quote_number"]
    issued = _post(client, db, REP, f"/sales/quotes/{number}/issue")
    assert issued.status_code == 202, issued.text
    pending = _get(client, db, MANAGER, "/approvals").json()
    mine = next(a for a in pending if a["id"] == issued.json()["approval_request_id"])
    assert mine["subject"] == f"Quote {number} · Kaveri Textiles"
    assert mine["requested_by_name"] == "Rohan Joshi" and mine["decided_by_name"] is None


def test_activity_and_audit_name_people_and_records(client: TestClient, db: Session) -> None:
    """The Activity list and the audit log say "Kaveri Textiles", "QT-1004" and "Rohan Joshi",
    not "lead 5", a UUID or "User #3" (owner's UI bar, 2026-11-22)."""
    assert _post(client, db, MANAGER, "/catalog/products", PRINTER).status_code == 201
    lead_id = _post(client, db, REP, "/sales/leads", {
        "company_name": "Kaveri Textiles", "product_sku": PRINTER["sku"], "quantity": 2,
        "budget_amount": "40000.00", "contact_email": "meera@kaveritextiles.example",
    }).json()["result"]["lead_id"]
    _post(client, db, REP, f"/sales/leads/{lead_id}/qualify")
    opportunity_id = _post(client, db, REP, f"/sales/leads/{lead_id}/opportunity"
                           ).json()["result"]["opportunity_id"]
    number = _post(client, db, REP, f"/sales/opportunities/{opportunity_id}/quotes",
                   {"lines": [{"product_sku": PRINTER["sku"], "quantity": 2}],
                    "discount_pct": "15"}).json()["result"]["quote_number"]
    approval_id = _post(client, db, REP, f"/sales/quotes/{number}/issue"
                        ).json()["approval_request_id"]
    decided = _post(client, db, MANAGER, f"/approvals/{approval_id}/decision",
                    {"decision": "approve"})
    assert decided.status_code == 200, decided.text

    runs = _get(client, db, REP, "/workflow-runs").json()["items"]
    texts = [r["request_text"] for r in runs]
    assert {"create lead · Kaveri Textiles", "qualify lead · Kaveri Textiles",
            "create opportunity · Kaveri Textiles", "draft a quote · Kaveri Textiles"} <= set(texts)
    assert {r["workflow_type"] for r in runs if r["system_config"] == "direct"} == {"sales"}

    rows = _get(client, db, ADMIN, "/audit-logs", limit=200).json()["items"]
    by_action = {r["action"]: r for r in rows}
    assert by_action["tool.qualify_lead"]["record_label"] == "Kaveri Textiles"
    assert by_action["tool.qualify_lead"]["actor_name"] == "Rohan Joshi"
    assert by_action["tool.create_quote"]["record_label"] == number
    assert by_action["tool.create_product"]["record_label"] == PRINTER["sku"]
    approved = by_action["approval.approved"]
    assert approved["record_label"] == number          # an approval is named by what it approves
    assert approved["actor_name"] == "Vikram Nair"
    # a record that no longer resolves (or a new kind) simply has no label
    assert all(set(r) >= {"actor_name", "record_label"} for r in rows)


def test_ticket_list_names_the_company(client: TestClient, db: Session) -> None:
    items = _get(client, db, AGENT, "/support/tickets", limit=100).json()["items"]
    with_customer = [t for t in items if t["customer_number"]]
    assert with_customer and all(t["company"] for t in with_customer)
    first = with_customer[0]
    found = _get(client, db, AGENT, "/support/tickets", q=first["company"]).json()["items"]
    assert first["ticket_number"] in {t["ticket_number"] for t in found}


def test_metrics_report_runs_by_day(client: TestClient, db: Session) -> None:
    body = _get(client, db, ADMIN, "/metrics/summary").json()
    assert isinstance(body["runs_by_day"], list)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", body["business_today"])
    assert all(r["day"] <= body["business_today"] for r in body["runs_by_day"])
