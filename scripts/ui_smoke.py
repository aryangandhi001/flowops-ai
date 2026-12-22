"""End-to-end check of the built dashboard on a freshly seeded database (Phase 8 exit criterion).

Every call goes through `vite preview`'s proxy (port 4173), the same path the browser uses.
Run it against a *fresh* seed (it submits and approves a refund), with the API's clock pinned to
the seed world's date so the return windows behave as the fixtures describe:

    FLOWOPS_DB_NAME=flowops_ui_check make migrate seed
    FLOWOPS_DB_NAME=flowops_ui_check FLOWOPS_FROZEN_NOW=2026-10-20T10:00:00+00:00 \
        uvicorn app.main:create_app --factory --port 8000     # from backend/
    (cd frontend && npm run build && npx vite preview --port 4173)
    python3 scripts/ui_smoke.py
"""
import json
import os
import re
import sys
import urllib.request

BASE = os.environ.get("FLOWOPS_UI_BASE", "http://localhost:4173")   # :8080 for docker compose
results: list[tuple[str, str, int, str]] = []


def call(method: str, path: str, token: str | None = None, body: object = None,
         who: str = "") -> tuple[int, object]:
    # The page and bundle are requested as a browser does; API calls as the fetch client does.
    headers = {"Accept": "application/json" if path.startswith("/api/") else "text/html,*/*"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
        headers["Idempotency-Key"] = f"smoke-{len(results)}-{path}"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        # B310: BASE is set by CI or the developer, http://localhost by default
        with urllib.request.urlopen(req) as r:  # nosec B310
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    text = raw.decode()
    parsed = json.loads(text) if text.startswith(("{", "[")) else text
    return status, parsed


def check(label: str, ok: bool, status: int, note: str = "") -> None:
    results.append((label, "PASS" if ok else "FAIL", status, note))


# 1. the built app is served
s, html = call("GET", "/")
check("GET / serves the built app", s == 200 and '<div id="root">' in str(html), s)
asset = re.search(r'src="(/assets/[^"]+\.js)"', str(html))
s2, _ = call("GET", asset.group(1)) if asset else (0, None)
check("GET the JS bundle", s2 == 200, s2, asset.group(1) if asset else "no asset")

# 2. development sign-in through the proxy
def login(email: str) -> str:
    s, body = call("POST", "/api/v1/auth/dev-token", body={"email": email})
    check(f"dev sign-in {email}", s == 200, s)
    return body["access_token"]  # type: ignore[index]

agent, manager = login("support.agent1@flowops.local"), login("finance.manager1@flowops.local")
s, me = call("GET", "/api/v1/me", agent)
check("GET /me", s == 200 and me["role"] == "support_agent", s)  # type: ignore[index]

# 3. every list the views read, on the fresh seed
for path, token, expect_min in [
        ("/api/v1/sales/leads", agent, 1), ("/api/v1/sales/opportunities", agent, 1),
        ("/api/v1/sales/quotes", agent, 1), ("/api/v1/orders", agent, 8),
        ("/api/v1/support/tickets", agent, 2), ("/api/v1/finance/invoices", agent, 8),
        ("/api/v1/finance/refunds", agent, 0), ("/api/v1/finance/credit-notes", agent, 0),
        ("/api/v1/escalations?status=open", agent, 0), ("/api/v1/audit-logs", manager, 0),
        ("/api/v1/workflow-runs?limit=10", agent, 0)]:
    s, page = call("GET", path, token)
    ok_page = isinstance(page, dict) and "items" in page
    n = len(page["items"]) if ok_page else -1  # type: ignore[index]
    note = f"{n} rows" if ok_page else f"{page.get('code')}: {page.get('detail')}"
    check(f"GET {path}", s == 200 and n >= expect_min, s, note)
s, reports = call("GET", "/api/v1/benchmark/reports", agent)
check("GET /benchmark/reports", s == 200 and len(reports) > 10, s, f"{len(reports)} reports")
s, rep = call("GET", "/api/v1/benchmark/reports/20261121-1500-compare-ABC-heldout", agent)
check("GET the A/B/C comparison", s == 200 and rep["comparison"] is not None, s)

# 4. the full refund path from the New task form to a paid refund
s, run = call("POST", "/api/v1/workflow-runs", agent, {
    "request_text": "ABC Technologies says one scanner kit on ORD-1001 arrived cracked. They want "
                    "their money back, not a replacement.", "system_config": "flowops"})
check("POST /workflow-runs (Config C, no model: fallbacks)", s == 201
      and run["status"] == "awaiting_approval", s,
      run.get("status", "") if isinstance(run, dict) else "")
s, queue = call("GET", "/api/v1/approvals?status=pending", manager)
mine = [a for a in queue if a["requested_by_run_id"] == run["id"]]  # type: ignore[index,union-attr]
check("approval queue shows it to the finance manager", s == 200 and len(mine) == 1, s,
      mine[0]["amount"] if mine else "")
s, own = call("POST", f"/api/v1/approvals/{mine[0]['id']}/decision", agent, {"decision": "approve"})
check("the requester cannot approve it", s == 403, s,
      own.get("code", "") if isinstance(own, dict) else "")
s, decided = call("POST", f"/api/v1/approvals/{mine[0]['id']}/decision", manager,
                  {"decision": "approve", "note": "smoke test"})
check("manager approves; run resumes", s == 200 and decided["run"]["status"] == "completed", s,
      decided["run"]["status"] if isinstance(decided, dict) and decided.get("run") else "")
s, detail = call("GET", f"/api/v1/workflow-runs/{run['id']}", agent)  # type: ignore[index]
verify = next((st["output"] for st in detail["steps"] if st["node"] == "verify"), {})
check("run timeline: steps, tools, verified result", s == 200 and verify.get("verified") is True
      and len(detail["tool_executions"]) >= 5, s,  # type: ignore[index]
      f"{len(detail['steps'])} steps, {len(detail['tool_executions'])} tool calls")
s, refunds = call("GET", "/api/v1/finance/refunds", agent)
check("finance view shows the processed refund", refunds["items"][0]["status"] == "processed"
      and refunds["items"][0]["amount"] == "14160.00", s, refunds["items"][0]["refund_number"])
s, notes = call("GET", "/api/v1/finance/credit-notes", agent)
check("paired credit note listed", s == 200 and len(notes["items"]) == 1, s)  # type: ignore[index]

# 5. a direct action, metrics, audit chain
s, ticket = call("POST", "/api/v1/support/tickets", agent, {
    "channel": "portal", "subject": "Printer jams", "description": "Thermal printer jams daily",
    "customer_number": "CUST-1002"})
check("direct action form: open a ticket", s == 201 and ticket["status"] == "succeeded", s,
      ticket["result"]["ticket_number"]
      if isinstance(ticket, dict) and ticket.get("result") else "")
s, metrics = call("GET", "/api/v1/metrics/summary", manager)
check("overview metrics", s == 200
      and any(r["status"] == "completed" for r in metrics["runs"]), s)
s, chain = call("GET", "/api/v1/audit-logs/verify", manager)
check("audit chain verifies", s == 200 and chain["valid"] is True, s,
      f"{chain['rows_checked']} rows")
s, _ = call("GET", "/api/v1/audit-logs", agent)
check("support agent refused the audit log", s == 403, s)

width = max(len(r[0]) for r in results)
for label, verdict, status, note in results:
    print(f"{verdict}  {label:<{width}}  {status}  {note}")
failed = [r for r in results if r[1] == "FAIL"]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
