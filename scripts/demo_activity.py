"""Fill a *demo* database with realistic activity, so the dashboard can be looked at and
photographed with real data instead of empty pages (Phase 11, step 6).

Everything goes through the API as the seeded users would do it: free-text requests taken from
the benchmark's dev scenarios (handled by Config A, rules only, no model), guided form actions,
a whole sale from lead to invoice, imports of a price list and a customer list, approvals, and
escalation work. Use a throwaway database and the demo clock (the seed world's date):

    createdb flowops_demo   (see scripts/db.sh), then
    FLOWOPS_DB_NAME=flowops_demo make migrate seed
    FLOWOPS_DB_NAME=flowops_demo FLOWOPS_FROZEN_NOW=2026-10-20T10:00:00+05:30 \\
        uvicorn app.main:create_app --factory --port 8000          # from backend/
    FLOWOPS_DB_NAME=flowops_demo python scripts/demo_activity.py --spread-days 14

``--spread-days N`` then moves the demo runs' start times back over the last N days (newest
first), so the Overview's 14-day chart has a shape. It edits only ``workflow_runs`` timestamps,
which no hash covers, and refuses to run unless the database name contains "demo".
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from typing import Any

BASE = os.environ.get("FLOWOPS_DEMO_BASE", "http://localhost:8000")
TOKENS: dict[str, str] = {}


def call(method: str, path: str, who: str, body: object = None) -> tuple[int, Any]:
    headers = {"Accept": "application/json", "Authorization": f"Bearer {token(who)}"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
        headers["Idempotency-Key"] = str(uuid.uuid4())
    req = urllib.request.Request(f"{BASE}/api/v1{path}", data=data, headers=headers, method=method)
    try:
        # B310: BASE is the developer's own setting, http://localhost by default
        with urllib.request.urlopen(req, timeout=120) as r:  # nosec B310
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def token(who: str) -> str:
    if who not in TOKENS:
        req = urllib.request.Request(f"{BASE}/api/v1/auth/dev-token", method="POST",
                                     data=json.dumps({"email": f"{who}@flowops.local"}).encode(),
                                     headers={"Content-Type": "application/json"})
        # B310: as in call()
        with urllib.request.urlopen(req, timeout=30) as r:  # nosec B310
            TOKENS[who] = json.loads(r.read())["access_token"]
    return TOKENS[who]


def say(label: str, status: int, body: Any) -> Any:
    outcome = body.get("status") if isinstance(body, dict) else body
    print(f"{status:>3}  {label:<60} {outcome}")
    return body


def request(who: str, text: str) -> Any:
    s, b = call("POST", "/workflow-runs", who, {"request_text": text, "system_config": "deterministic"})
    return say(f"{who}: {text[:52]}", s, b)


def act(who: str, path: str, body: object, label: str, method: str = "POST") -> Any:
    s, b = call(method, path, who, body)
    return say(f"{who}: {label}", s, b)


PRODUCTS_CSV = """sku,name,unit_price,is_physical
SCN-2000,Handheld Barcode Scanner 2000,14500.00,yes
PRN-4000-BLK,Laser Printer 4000 (black),18500.00,yes
KSK-15,Self-service Kiosk 15-inch,64000.00,yes
SUP-PRIORITY,Priority Support (per site per year),24000.00,no
TRN-ONSITE,On-site Training Day,18000.00,no
"""

COMPANIES_CSV = """company_name,domain,industry,contact_name,contact_email,contact_phone,contact_title,customer,payment_terms_days
Kaveri Textiles,kaveritextiles.example,Textiles,Meera Iyer,meera@kaveritextiles.example,+91 98450 11223,Purchase head,yes,30
Kaveri Textiles,,,Arjun Rao,arjun@kaveritextiles.example,,Accounts,,
Narmada Agro Exports,narmadaagro.example,Agriculture,Ravi Patel,ravi@narmadaagro.example,+91 98250 44556,Owner,yes,30
Godavari Paper Mills,godavaripaper.example,Manufacturing,Lakshmi Reddy,lakshmi@godavaripaper.example,,Operations manager,no,
Tapti Motors,taptimotors.example,Automotive,Sanjay Kulkarni,sanjay@taptimotors.example,,IT head,no,
"""

FREE_TEXT = [
    ("support.agent1", "ABC Technologies says one of the barcode scanners (HW-SCN) on order ORD-1001 arrived "
                       "with a cracked casing. They want a refund for that unit."),
    ("support.agent1", "ABC Foods reports that the POS terminal delivered on ORD-1008 has a cracked screen."),
    ("support.agent1", "Sahyadri Pharma is chasing order ORD-1006: the onboarding package still has not been "
                       "delivered and they are upset about the delay."),
    ("support.agent1", "A customer emailed that their delivery arrived damaged and they want a refund."),
    ("support.agent2", "Two of the ten scanners delivered to ABC Technologies on ORD-1001 are dead on arrival. "
                       "Photos are attached. Please ship replacements."),
    ("support.agent2", "Bharat Retail wants a full refund of all 20 FlowSuite Standard seats on ORD-1004; they "
                       "say the licences never worked."),
    ("finance.analyst1", "Allocate payment HDFC-NEFT-60001 from Bharat Retail."),
    ("finance.analyst1", "Match payment SBI-NEFT-77411 from Sahyadri Pharma."),
    ("finance.analyst1", "Run a reconciliation check on invoice INV-1004."),
    ("finance.analyst1", "Raise an ₹8,000 credit note against INV-1006 (Sahyadri) for the onboarding delay."),
    ("finance.analyst1", "Can you match payment HDFC-TXN-88120?"),
    ("sales.rep1", "Had a call with Meridian Hotels today, they're keen on 12 of our POS terminals (HW-POS) "
                   "for their restaurants. Can you log it?"),
    ("sales.rep1", "Sunrise Bakers asked about FlowSuite Enterprise (FS-ENT). No numbers yet."),
    ("sales.rep1", "Orion Logistics wants 10 FS-STD seats on their open opportunity; offer them 15% off and "
                   "send the quote."),
    ("sales.rep2", "Vistara Hospitality has accepted quote QT-1001. Please book the order."),
]


def guided_sale() -> None:
    lead = act("sales.rep1", "/sales/leads", {
        "company_name": "Kaveri Textiles", "product_sku": "PRN-4000-BLK", "quantity": 6,
        "budget_amount": "105000.00", "contact_name": "Meera Iyer",
        "contact_email": "meera@kaveritextiles.example", "source": "phone"}, "lead Kaveri Textiles")
    lead_id = (lead.get("result") or {}).get("lead_id")
    if not lead_id:
        return
    act("sales.rep1", f"/sales/leads/{lead_id}/qualify", {}, "qualify the lead")
    opp = act("sales.rep1", f"/sales/leads/{lead_id}/opportunity", {}, "create the opportunity")
    opp_id = (opp.get("result") or {}).get("opportunity_id")
    quote = act("sales.rep1", f"/sales/opportunities/{opp_id}/quotes", {
        "lines": [{"product_sku": "PRN-4000-BLK", "quantity": 6}, {"product_sku": "TRN-ONSITE", "quantity": 1}],
        "discount_pct": "5"}, "draft the quote (5%)")
    number = (quote.get("result") or {}).get("quote_number")
    act("sales.rep1", f"/sales/quotes/{number}/issue", {}, f"issue {number}")
    accepted = act("sales.rep1", f"/sales/quotes/{number}/accept", {}, f"customer accepts {number}")
    order = (accepted.get("result") or {}).get("order_number")
    if order:
        act("finance.analyst1", f"/orders/{order}/invoice", {}, f"invoice {order}")

    lead2 = act("sales.rep2", "/sales/leads", {
        "company_name": "Narmada Agro Exports", "product_sku": "KSK-15", "quantity": 3,
        "budget_amount": "180000.00", "contact_email": "ravi@narmadaagro.example", "source": "referral"},
        "lead Narmada Agro")
    lead2_id = (lead2.get("result") or {}).get("lead_id")
    if lead2_id:
        act("sales.rep2", f"/sales/leads/{lead2_id}/qualify", {}, "qualify")
        opp2 = act("sales.rep2", f"/sales/leads/{lead2_id}/opportunity", {}, "opportunity")
        q2 = act("sales.rep2", f"/sales/opportunities/{(opp2.get('result') or {}).get('opportunity_id')}/quotes",
                 {"lines": [{"product_sku": "KSK-15", "quantity": 3}], "discount_pct": "14"},
                 "draft a 14% quote")
        act("sales.rep2", f"/sales/quotes/{(q2.get('result') or {}).get('quote_number')}/issue", {},
            "issue it (waits for a manager)")
    act("sales.rep1", "/sales/leads", {"company_name": "Tapti Motors", "product_sku": "SCN-2000",
                                       "quantity": 20, "source": "website"}, "lead Tapti Motors")
    act("sales.rep1", "/sales/leads", {"company_name": "Godavari Paper Mills", "product_sku": "SUP-PRIORITY",
                                       "source": "event"}, "lead Godavari Paper")


def payouts() -> None:
    """Manual payout mode (production, Phase 12): a small refund processed within the limit and
    paid from the bank with its UTR recorded; the larger approved one stays under "Payouts to
    make". Skipped when the API runs the simulated gateway."""
    s, config = call("GET", "/auth/config", "admin")
    if (config or {}).get("payout_mode") != "manual":
        print("payout mode is not manual: no bank payouts to record")
        return
    body = act("support.agent2", "/finance/refunds", {"invoice_number": "INV-1005", "amount": "2360.00",
                                                     "reason_code": "missing_item"}, "refund request INV-1005")
    number = ((body or {}).get("result") or {}).get("refund_number")
    if not number:
        return
    act("finance.analyst1", f"/finance/refunds/{number}/process", {}, f"process {number}")
    act("finance.analyst1", f"/finance/refunds/{number}/payout", {
        "reference": "ICICN52026102000418873", "method": "neft", "amount": "2360.00",
        "paid_on": "2026-10-20", "note": "Paid from the ICICI current account"}, f"record bank payout {number}")


def spread(days: int) -> None:
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
    from sqlalchemy import text

    from app.core.config import get_settings
    from app.database.session import get_engine
    name = get_settings().db_name
    if "demo" not in name:
        sys.exit(f"refusing to move timestamps in database {name!r}: its name must contain 'demo'")
    with get_engine("owner").begin() as conn:
        ids = [r[0] for r in conn.execute(text("SELECT id FROM workflow_runs ORDER BY started_at DESC"))]
        for i, run_id in enumerate(ids):
            back_days = min(days - 1, int((i / max(len(ids), 1)) ** 1.6 * days))
            hours = (i * 7) % 9
            conn.execute(text(
                "UPDATE workflow_runs SET started_at = started_at - make_interval(days => :d, hours => :h), "
                "finished_at = finished_at - make_interval(days => :d, hours => :h) WHERE id = :id"),
                {"d": back_days, "h": hours, "id": run_id})
    print(f"spread {len(ids)} runs over {days} days in {name}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spread-days", type=int, default=0)
    args = parser.parse_args()
    act("admin", "/catalog/products/import", {"csv": PRODUCTS_CSV}, "import 5 products")
    act("admin", "/companies/import", {"csv": COMPANIES_CSV}, "import 4 companies, 5 contacts")
    for who, text in FREE_TEXT:
        request(who, text)
    guided_sale()
    act("support.agent1", "/support/tickets", {"channel": "email", "subject": "Kiosk touchscreen unresponsive",
                                               "description": "Store 4 kiosk stopped responding to touch after the update.",
                                               "customer_number": "CUST-1002"}, "ticket Bharat Retail")
    act("support.agent2", "/support/tickets", {"channel": "phone", "subject": "Receipt printer paper jam",
                                               "description": "Printer at counter 2 jams every few receipts."},
        "ticket (no customer yet)")
    act("finance.analyst1", "/finance/payments", {
        "payment_reference": "KOTAK-NEFT-52001", "amount": "56200.00", "received_at": "2026-10-20T09:15:00+05:30",
        "payer_name": "Bharat Retail Solutions", "method": "bank_transfer", "customer_number": "CUST-1002",
        "memo": "INV-1004 balance"}, "record a payment")
    s, pending = call("GET", "/approvals", "finance.manager1")
    for a in (pending or [])[:1]:
        say("finance.manager1: approve " + str(a.get("subject")), *call(
            "POST", f"/approvals/{a['id']}/decision", "finance.manager1",
            {"decision": "approve", "note": "Photos checked; within policy."}))
    payouts()
    s, esc = call("GET", "/escalations?status=open&limit=5", "support.agent1")
    for e in (esc or {}).get("items", [])[:1]:
        if e["assigned_role"] == "support_agent":
            act("support.agent1", f"/escalations/{e['id']}/acknowledge", {"note": "Calling the customer"},
                "acknowledge an escalation")
    if args.spread_days:
        spread(args.spread_days)


if __name__ == "__main__":
    main()
