"""End-to-end check of the production stack (deploy/compose.yaml) over HTTPS, as a user would
reach it. Run by CI (job "production") against a stack started with FLOWOPS_DOMAIN=localhost
(Caddy's internal CA; its root certificate is passed in FLOWOPS_CA_FILE, so TLS is verified):

    FLOWOPS_BASE=https://localhost FLOWOPS_CA_FILE=caddy-root.crt \
    FLOWOPS_ADMIN_EMAIL=... FLOWOPS_ADMIN_PASSWORD=... python3 scripts/prod_smoke.py

Checks: HTTPS + redirect + security headers; development endpoints absent; password sign-in;
the admin must set up two-step sign-in (MFA) before anything else, does so, and then signs in
with a code; admin creates a user who must change a temporary password; role-limited reads and
a direct action; deactivation revokes tokens at once; login rate limit; the audit chain verifies.
Prints a table and exits non-zero on any failure. Writes the created ticket number to
FLOWOPS_SMOKE_OUT (used by the backup/restore check that follows in CI) and the admin's MFA
secret to FLOWOPS_SMOKE_MFA_OUT (the browser tests compute codes from it).
"""
import base64
import hashlib
import hmac
import json
import os
import socket
import ssl
import struct
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = os.environ.get("FLOWOPS_BASE", "https://localhost")
CTX = ssl.create_default_context(cafile=os.environ.get("FLOWOPS_CA_FILE") or None)
ADMIN_EMAIL = os.environ["FLOWOPS_ADMIN_EMAIL"]
ADMIN_PASSWORD = os.environ["FLOWOPS_ADMIN_PASSWORD"]
results: list[tuple[str, bool, str]] = []


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


OPENER = urllib.request.build_opener(urllib.request.HTTPSHandler(context=CTX), NoRedirect)


def call(method: str, path: str, token: str | None = None, body: object = None,
         base: str = BASE) -> tuple[int, dict[str, str], object]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
        headers["Idempotency-Key"] = str(uuid.uuid4())
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with OPENER.open(req, timeout=60) as r:
            status, hdrs, raw = r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        status, hdrs, raw = e.code, dict(e.headers), e.read()
    text = raw.decode(errors="replace")
    try:
        parsed: object = json.loads(text)
    except ValueError:
        parsed = text
    return status, {k.lower(): v for k, v in hdrs.items()}, parsed


def check(label: str, ok: bool, note: object = "") -> bool:
    results.append((label, bool(ok), str(note)[:140]))
    return bool(ok)


def login(email: str, password: str) -> tuple[int, object]:
    s, _, body = call("POST", "/api/v1/auth/login", body={"email": email, "password": password})
    return s, body


def totp(secret_b32: str, step: int) -> str:
    """RFC 6238, as an authenticator app computes it (SHA-1, 6 digits, 30 s)."""
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    return str((struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 10**6).zfill(6)


def closed(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(2)
        return sock.connect_ex(("127.0.0.1", port)) != 0


# 1. the edge: HTTPS, redirect, headers, app shell
s, h, html = call("GET", "/")
check("HTTPS serves the dashboard (TLS verified)", s == 200 and '<div id="root">' in str(html), s)
for name in ("strict-transport-security", "content-security-policy", "x-frame-options",
             "x-content-type-options", "referrer-policy"):
    check(f"header {name}", name in h, h.get(name, "missing"))
check("no Server header", "server" not in h, h.get("server", ""))
s, h, _ = call("GET", "/", base=BASE.replace("https://", "http://"))
check("HTTP redirects to HTTPS", s in (301, 308) and h.get("location", "").startswith("https://"),
      f"{s} {h.get('location')}")
check("client routes fall back to the app", call("GET", "/runs/abc")[0] == 200)
check("liveness probe /healthz", call("GET", "/healthz")[0] == 200)

# 2. nothing internal is exposed
for port, what in ((8000, "API"), (5432, "PostgreSQL"), (2019, "Caddy admin")):
    check(f"{what} port {port} not reachable from outside", closed(port))
# Only /api/* and /healthz reach the API; any other path is the dashboard's index.html.
check("interactive API docs are not served", "swagger" not in str(call("GET", "/docs")[2]).lower())
check("readiness probe stays internal", "revision" not in str(call("GET", "/readyz")[2]))
s, _, cfg = call("GET", "/api/v1/auth/config")
check("auth config: password only, version reported",
      isinstance(cfg, dict) and cfg.get("password_login") is True
      and cfg.get("dev_login") is False and bool(cfg.get("version")), cfg)
s, _, _ = call("POST", "/api/v1/auth/dev-token", body={"email": ADMIN_EMAIL})
check("development sign-in is absent (404)", s == 404, s)

# 3. password sign-in and the admin
s, body = login(ADMIN_EMAIL, "definitely not the password")
check("wrong password refused (401)", s == 401, s)
s, body = login(ADMIN_EMAIL, ADMIN_PASSWORD)
check("admin signs in with a password", s == 200, s)
admin = body["access_token"] if isinstance(body, dict) and "access_token" in body else ""
s, _, me = call("GET", "/api/v1/me", admin)
check("admin identity", s == 200 and isinstance(me, dict) and me.get("role") == "admin", me)

# 3b. two-step sign-in (Phase 13): required for admins in production
s, _, err = call("GET", "/api/v1/admin/users", admin)
check("admin must set up MFA before anything else", s == 403 and isinstance(err, dict)
      and err.get("code") == "MFA_SETUP_REQUIRED", err)
s, _, setup = call("POST", "/api/v1/auth/mfa/setup", admin)
secret = setup.get("secret", "") if isinstance(setup, dict) else ""
check("MFA set-up gives a secret and an otpauth URI", s == 200 and bool(secret)
      and str(setup.get("otpauth_uri", "")).startswith("otpauth://totp/"), s)
step = int(time.time()) // 30
s, _, enabled = call("POST", "/api/v1/auth/mfa/confirm", admin, {"code": totp(secret, step)})
check("MFA confirmed with a code; 10 recovery codes", s == 200 and isinstance(enabled, dict)
      and len(enabled.get("recovery_codes", [])) == 10, s)
old_admin, admin = admin, enabled.get("access_token", "") if isinstance(enabled, dict) else ""
check("enabling MFA signs out the older session", call("GET", "/api/v1/me", old_admin)[0] == 401)
s, body = login(ADMIN_EMAIL, ADMIN_PASSWORD)
ticket_ = body.get("ticket", "") if isinstance(body, dict) else ""
check("password alone now gives a ticket, not a session",
      s == 200 and isinstance(body, dict) and body.get("mfa_required") is True
      and "access_token" not in body, s)
check("the ticket is not a session", call("GET", "/api/v1/me", ticket_)[0] == 401)
s, _, body = call("POST", "/api/v1/auth/mfa/verify", body={"ticket": ticket_, "code": "000000"})
check("a wrong code is refused (401)", s == 401, s)
s, _, body = call("POST", "/api/v1/auth/mfa/verify",
                  body={"ticket": ticket_, "code": totp(secret, step + 1)})
check("the next code completes sign-in", s == 200 and isinstance(body, dict)
      and bool(body.get("access_token")), s)
admin = body.get("access_token", "") if isinstance(body, dict) else ""
mfa_out = os.environ.get("FLOWOPS_SMOKE_MFA_OUT")
if mfa_out and secret:
    with open(mfa_out, "w", encoding="utf-8") as f:
        f.write(secret)

# 4. a new user with a temporary password
agent_email, temp, own = f"agent.{uuid.uuid4().hex[:6]}@example.com", "temporary passphrase 1", \
    "the agent's own passphrase"
s, _, row = call("POST", "/api/v1/admin/users", admin, {
    "email": agent_email, "display_name": "Smoke Agent", "role": "support_agent",
    "temporary_password": temp})
check("admin creates a support agent", s == 201, row)
s, body = login(agent_email, temp)
agent = body["access_token"] if isinstance(body, dict) and "access_token" in body else ""
check("agent signs in with the temporary password", s == 200, s)
s, _, err = call("GET", "/api/v1/support/tickets", agent)
check("temporary password blocks work until changed", s == 403 and isinstance(err, dict) and
      err.get("code") == "PASSWORD_CHANGE_REQUIRED", err)
s, _, body = call("POST", "/api/v1/auth/change-password", agent,
                  {"current_password": temp, "new_password": own})
check("agent changes the password", s == 200, s)
old_agent, agent = agent, body["access_token"] if isinstance(body, dict) else ""
check("the pre-change token is revoked", call("GET", "/api/v1/me", old_agent)[0] == 401)

# 5. real work under the agent's role
s, _, page = call("GET", "/api/v1/support/tickets", agent)
check("agent reads tickets", s == 200 and isinstance(page, dict) and "items" in page, s)
check("agent cannot read the audit log (403)", call("GET", "/api/v1/audit-logs", agent)[0] == 403)
s, _, done = call("POST", "/api/v1/support/tickets", agent, {
    "channel": "portal", "subject": "Smoke test ticket", "description": "created by prod_smoke"})
ticket = (done.get("result") or {}).get("ticket_number") if isinstance(done, dict) else None
check("agent creates a ticket (direct action)", s == 201 and bool(ticket), done)
s, _, run = call("POST", "/api/v1/workflow-runs", agent,
                 {"request_text": "Create a ticket: the scanner at the front desk is jammed"})
check("a workflow run executes (rules, no model)", s < 500 and isinstance(run, dict),
      run if s >= 400 else (run.get("status") if isinstance(run, dict) else run))

# 6. revocation by an admin
agent_id = row.get("id") if isinstance(row, dict) else None
s, _, _ = call("PATCH", f"/api/v1/admin/users/{agent_id}", admin, {"is_active": False})
check("admin deactivates the agent", s == 200, s)
check("the agent's token stops working at once", call("GET", "/api/v1/me", agent)[0] == 401)
check("the agent can no longer sign in", login(agent_email, own)[0] == 401)

# 7. tamper evidence
s, _, chain = call("GET", "/api/v1/audit-logs/verify", admin)
check("audit chain verifies", s == 200 and isinstance(chain, dict) and chain.get("valid") is True,
      chain)

# 8. login rate limit (last: it uses up this IP's login budget for a minute). The limit counts
# per fixed one-minute window, so 13 attempts can straddle a boundary (7 + 6) and never exceed 10;
# any 21 attempts made within two windows put at least 11 into one of them.
codes: list[int] = []
s, h = 0, {}
for _ in range(21):
    wrong = {"email": "nobody@example.com",
             "password": "wrong wrong wrong"}  # nosec B105 # wrong on purpose
    s, h, body = call("POST", "/api/v1/auth/login", body=wrong)
    codes.append(s)
    if s == 429:
        break
check("login is rate limited (429 + Retry-After)", s == 429 and "retry-after" in h,
      f"{codes}")

out = os.environ.get("FLOWOPS_SMOKE_OUT")
if out and ticket:
    with open(out, "w", encoding="utf-8") as f:
        f.write(str(ticket))

width = max(len(label) for label, _, _ in results)
for label, ok, note in results:
    print(f"{'PASS' if ok else 'FAIL'}  {label:<{width}}  {note if not ok else ''}")
failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
