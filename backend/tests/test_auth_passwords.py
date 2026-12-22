"""Production sign-in: password hashing and policy, login, lockout, revocation, forced password
change, admin user management and the operator CLI (migration 0003, owner decision 2026-11-21)."""

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager

import factories as f
import pytest
from conftest import violates
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.admin import __main__ as admin_cli
from app.api.deps import get_session, get_unit_session
from app.core import passwords
from app.core.config import Settings
from app.core.errors import ValidationFailedError
from app.core.passwords import (
    check_password_policy,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.core.security import Role
from app.main import create_app
from app.models import AuditLog, User

GOOD = "correct horse battery staple"
OTHER = "a completely different phrase"
PROBLEM = "application/problem+json"


@pytest.fixture(autouse=True)
def _fast_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Production cost is N=2^17 (128 MiB, ~0.2 s); tests use N=2^10 so the suite stays fast.
    ``test_production_parameters`` checks the real setting separately."""
    monkeypatch.setattr(passwords, "LOG2_N", 10)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _with_password(db: Session, email: str | None = None, password: str = GOOD,
                   **o: object) -> User:
    if isinstance(o.get("role"), str):
        o["role"] = Role(o["role"])
    user = f.make_user(db, **({"email": email} if email else {}), **o)
    user.password_hash = hash_password(password)
    db.flush()
    return user


def _login(client: TestClient, email: str, password: str = GOOD) -> object:
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def _token(client: TestClient, email: str, password: str = GOOD) -> str:
    response = _login(client, email, password)
    assert response.status_code == 200, response.text  # type: ignore[attr-defined]
    return response.json()["access_token"]  # type: ignore[attr-defined,no-any-return]


def _dev_token(client: TestClient, email: str) -> str:
    r = client.post("/api/v1/auth/dev-token", json={"email": email})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]  # type: ignore[no-any-return]


def _code(response: object) -> str:
    return response.json()["code"]  # type: ignore[attr-defined,no-any-return]


# --- hashing and policy ------------------------------------------------------------------------

def test_hash_round_trip_and_salt() -> None:
    a, b = hash_password(GOOD), hash_password(GOOD)
    assert a != b and a.startswith("scrypt$10$8$1$")        # fresh salt each time
    assert verify_password(GOOD, a) and verify_password(GOOD, b)
    assert not verify_password(OTHER, a)
    assert GOOD not in a


@pytest.mark.parametrize("stored", [None, "", "bcrypt$x", "scrypt$10$8$1$!!$!!",
                                    "scrypt$40$8$1$AAAA$AAAA", "scrypt$10$8$1$AAAA"])
def test_missing_or_malformed_hash_never_matches(stored: str | None) -> None:
    assert not verify_password(GOOD, stored)


def test_over_long_password_is_refused_without_hashing() -> None:
    stored = hash_password(GOOD)
    assert not verify_password("x" * 10_000, stored)


def test_rehash_when_parameters_change(monkeypatch: pytest.MonkeyPatch) -> None:
    stored = hash_password(GOOD)
    assert not needs_rehash(stored)
    monkeypatch.setattr(passwords, "LOG2_N", 11)
    assert needs_rehash(stored) and verify_password(GOOD, stored)   # old hashes still verify


def test_production_parameters() -> None:
    # Read from the source, not the module (the autouse fixture lowered the module value).
    from pathlib import Path
    source = Path(passwords.__file__).read_text(encoding="utf-8")
    assert "LOG2_N = 17" in source and "\nR = 8" in source and "\nP = 1" in source


@pytest.mark.parametrize(("password", "reason"), [
    ("short", "at least 12"),
    ("password1234", "common"),
    ("aaaaaaaaaaaaaaaa", "common"),
    ("x" * 129, "at most 128"),
    ("priya.sharma-is-me", "email name"),
])
def test_policy_refusals(password: str, reason: str) -> None:
    with pytest.raises(ValidationFailedError) as caught:
        check_password_policy(password, email="priya.sharma@acme.example")
    assert reason in caught.value.detail


def test_policy_accepts_a_long_passphrase() -> None:
    check_password_policy(GOOD, email="priya.sharma@acme.example", display_name="Priya Sharma")


def test_system_principal_cannot_hold_a_password(db: Session) -> None:
    system = db.scalars(select(User).where(User.email == "system@flowops.local")).one()
    with violates(db, "ck_users_system_has_no_password"):
        system.password_hash = hash_password(GOOD)
        db.flush()


# --- login ------------------------------------------------------------------------------------

def test_login_returns_a_working_token(client: TestClient, db: Session) -> None:
    user = _with_password(db)
    body = _login(client, user.email).json()  # type: ignore[attr-defined]
    assert body["token_type"] == "bearer" and body["expires_in"] > 0
    assert body["user"]["email"] == user.email and body["user"]["must_change_password"] is False
    me = client.get("/api/v1/me", headers=_auth(body["access_token"]))
    assert me.status_code == 200 and me.json()["id"] == user.id
    assert user.last_login_at is not None and user.failed_logins == 0


def test_email_is_case_and_space_insensitive(client: TestClient, db: Session) -> None:
    user = _with_password(db)
    assert _login(client, f"  {user.email.upper()} ").status_code == 200  # type: ignore[attr-defined]


def test_wrong_password_unknown_email_and_no_password_look_the_same(
        client: TestClient, db: Session) -> None:
    user = _with_password(db)
    answers = [_login(client, user.email, OTHER),
               _login(client, "nobody@nowhere.example"),
               _login(client, "support.agent1@flowops.local")]   # seeded: no password
    bodies = [(r.status_code, r.json()["code"], r.json()["detail"])  # type: ignore[attr-defined]
              for r in answers]
    assert len(set(bodies)) == 1 and bodies[0][:2] == (401, "UNAUTHENTICATED")


def test_system_principal_cannot_sign_in(client: TestClient) -> None:
    assert _login(client, "system@flowops.local").status_code == 401  # type: ignore[attr-defined]


def test_lockout_after_repeated_failures(client: TestClient, db: Session,
                                         settings: Settings) -> None:
    user = _with_password(db)
    for _ in range(settings.login_max_failures - 1):
        assert _login(client, user.email, OTHER).status_code == 401  # type: ignore[attr-defined]
    assert user.locked_until is None and user.failed_logins == settings.login_max_failures - 1
    assert _login(client, user.email, OTHER).status_code == 401  # type: ignore[attr-defined]
    assert user.locked_until is not None
    # Locked: even the right password is refused, with the same generic answer.
    locked = _login(client, user.email)
    assert locked.status_code == 401  # type: ignore[attr-defined]
    # When the lock expires, the right password works and the counters reset.
    user.locked_until = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    db.flush()
    assert _login(client, user.email).status_code == 200  # type: ignore[attr-defined]
    assert user.locked_until is None and user.failed_logins == 0


def test_failed_logins_are_audited_and_survive_the_401(client: TestClient, db: Session) -> None:
    user = _with_password(db)
    before = db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1)) or 0
    _login(client, user.email, OTHER)
    _login(client, "nobody@nowhere.example")
    _login(client, user.email)
    rows = db.scalars(select(AuditLog).where(AuditLog.id > before).order_by(AuditLog.id)).all()
    assert [(r.action, r.outcome, r.changes.get("reason")) for r in rows] == [
        ("auth.login", "failed", "wrong_password"),
        ("auth.login", "failed", "unknown_or_no_password"),
        ("auth.login", "succeeded", None)]
    assert all(GOOD not in str(r.changes) and OTHER not in str(r.changes) for r in rows)


def test_inactive_account_cannot_sign_in(client: TestClient, db: Session) -> None:
    user = _with_password(db, is_active=False)
    assert _login(client, user.email).status_code == 401  # type: ignore[attr-defined]


def test_password_bounds_are_enforced_before_hashing(client: TestClient) -> None:
    r = client.post("/api/v1/auth/login", json={"email": "a@b.example", "password": "x" * 129})
    assert r.status_code == 400


# --- revocation and password change ------------------------------------------------------------

def test_change_password_revokes_older_tokens(client: TestClient, db: Session) -> None:
    user = _with_password(db)
    old = _token(client, user.email)
    r = client.post("/api/v1/auth/change-password", headers=_auth(old),
                    json={"current_password": GOOD, "new_password": OTHER})
    assert r.status_code == 200, r.text
    new = r.json()["access_token"]
    assert client.get("/api/v1/me", headers=_auth(old)).status_code == 401
    assert client.get("/api/v1/me", headers=_auth(new)).status_code == 200
    assert _login(client, user.email, GOOD).status_code == 401  # type: ignore[attr-defined]
    assert _login(client, user.email, OTHER).status_code == 200  # type: ignore[attr-defined]


def test_change_password_needs_the_current_one(client: TestClient, db: Session) -> None:
    user = _with_password(db)
    token = _token(client, user.email)
    r = client.post("/api/v1/auth/change-password", headers=_auth(token),
                    json={"current_password": OTHER, "new_password": "yet another long phrase"})
    assert r.status_code == 400 and _code(r) == "VALIDATION_ERROR"     # 400: stay signed in
    assert client.get("/api/v1/me", headers=_auth(token)).status_code == 200


def test_change_password_applies_the_policy(client: TestClient, db: Session) -> None:
    user = _with_password(db)
    token = _token(client, user.email)
    r = client.post("/api/v1/auth/change-password", headers=_auth(token),
                    json={"current_password": GOOD, "new_password": "short"})
    assert r.status_code == 400 and "at least 12" in r.json()["detail"]


def test_logout_revokes_every_token(client: TestClient, db: Session) -> None:
    user = _with_password(db)
    a, b = _token(client, user.email), _token(client, user.email)
    assert client.post("/api/v1/auth/logout", headers=_auth(a)).status_code == 204
    assert client.get("/api/v1/me", headers=_auth(a)).status_code == 401
    assert client.get("/api/v1/me", headers=_auth(b)).status_code == 401


def test_forced_password_change_blocks_everything_else(client: TestClient, db: Session) -> None:
    user = _with_password(db, role="support_agent", must_change_password=True)
    token = _token(client, user.email)
    assert client.get("/api/v1/me", headers=_auth(token)).json()["must_change_password"] is True
    blocked = client.get("/api/v1/support/tickets", headers=_auth(token))
    assert blocked.status_code == 403 and _code(blocked) == "PASSWORD_CHANGE_REQUIRED"
    r = client.post("/api/v1/auth/change-password", headers=_auth(token),
                    json={"current_password": GOOD, "new_password": OTHER})
    new = r.json()["access_token"]
    assert client.get("/api/v1/support/tickets", headers=_auth(new)).status_code == 200


# --- development sign-in in production -----------------------------------------------------------

@pytest.fixture
def prod_client(db: Session, settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings.model_copy(update={"env": "prod"}))
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_unit_session] = lambda: db
    with TestClient(app) as c:
        yield c


def test_auth_config_reports_methods(client: TestClient, prod_client: TestClient) -> None:
    from app import __version__
    dev, prod = (c.get("/api/v1/auth/config").json() for c in (client, prod_client))
    assert dt.date.fromisoformat(dev.pop("business_date"))        # the payout form's "today"
    assert dt.date.fromisoformat(prod.pop("business_date"))
    assert dev == {"password_login": True, "dev_login": True, "version": __version__,
                   "payout_mode": "simulated", "password_reset": False, "demo": None}
    assert prod == {"password_login": True, "dev_login": False, "version": __version__,
                    "payout_mode": "simulated", "password_reset": False, "demo": None}


def test_production_has_password_login_and_no_dev_token(prod_client: TestClient,
                                                         db: Session) -> None:
    user = _with_password(db)
    assert prod_client.post("/api/v1/auth/dev-token",
                            json={"email": user.email}).status_code == 404
    assert _login(prod_client, user.email).status_code == 200  # type: ignore[attr-defined]


@pytest.mark.parametrize("field", ["jwt_secret", "db_owner_password", "db_app_password",
                                   "mfa_key"])
def test_production_refuses_placeholder_secrets(settings: Settings, field: str) -> None:
    values = settings.model_dump()
    values.update(env="prod", frozen_now=None, **{field: "change-me-" + "x" * 40})
    for name in ("jwt_secret", "db_owner_password", "db_app_password", "mfa_key"):
        values[name] = values[name] if name == field else "s3cret-" + "y" * 40
    with pytest.raises(ValueError, match=field.upper()):
        Settings.model_validate({k: v for k, v in values.items()}, by_name=True)


# --- admin user management -----------------------------------------------------------------------

@pytest.fixture
def admin(client: TestClient) -> dict[str, str]:
    return _auth(_dev_token(client, "admin@flowops.local"))


def test_admin_creates_a_user_who_must_change_the_password(client: TestClient,
                                                           admin: dict[str, str]) -> None:
    r = client.post("/api/v1/admin/users", headers=admin, json={
        "email": "New.Hire@Acme.Example", "display_name": "New Hire", "role": "finance_analyst",
        "temporary_password": "temporary passphrase 1"})
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["email"] == "new.hire@acme.example" and row["must_change_password"] is True
    assert row["has_password"] is True and "password_hash" not in row
    token = _token(client, "new.hire@acme.example", "temporary passphrase 1")
    blocked = client.get("/api/v1/finance/invoices", headers=_auth(token))
    assert _code(blocked) == "PASSWORD_CHANGE_REQUIRED"
    listed = client.get("/api/v1/admin/users", headers=admin).json()
    assert "new.hire@acme.example" in [u["email"] for u in listed]
    assert "system@flowops.local" not in [u["email"] for u in listed]


@pytest.mark.parametrize(("body", "status"), [
    ({"email": "admin@flowops.local", "role": "admin"}, 409),          # taken
    ({"email": "x@acme.example", "role": "system"}, 400),              # not assignable
    ({"email": "not-an-email", "role": "admin"}, 400),
    ({"email": "y@acme.example", "role": "admin", "temporary_password": "short"}, 400),
])
def test_admin_create_refusals(client: TestClient, admin: dict[str, str],
                               body: dict[str, str], status: int) -> None:
    payload = {"display_name": "Someone", "temporary_password": "temporary passphrase 1", **body}
    assert client.post("/api/v1/admin/users", headers=admin, json=payload).status_code == status


def test_only_admins_manage_users(client: TestClient) -> None:
    manager = _auth(_dev_token(client, "finance.manager1@flowops.local"))
    assert client.get("/api/v1/admin/users", headers=manager).status_code == 403


def test_deactivation_signs_the_user_out_at_once(client: TestClient, db: Session,
                                                 admin: dict[str, str]) -> None:
    user = _with_password(db, role="support_agent")
    token = _token(client, user.email)
    r = client.patch(f"/api/v1/admin/users/{user.id}", headers=admin, json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert client.get("/api/v1/me", headers=_auth(token)).status_code == 401
    assert _login(client, user.email).status_code == 401  # type: ignore[attr-defined]


def test_admin_cannot_lock_themselves_out(client: TestClient, db: Session,
                                          admin: dict[str, str]) -> None:
    me = f.user_id(db, "admin@flowops.local")
    for body in ({"is_active": False}, {"role": "sales_rep"}):
        r = client.patch(f"/api/v1/admin/users/{me}", headers=admin, json=body)
        assert r.status_code == 403
    assert client.patch(f"/api/v1/admin/users/{me}", headers=admin,
                        json={"display_name": "Root"}).status_code == 200


def test_role_change_applies_on_the_next_request(client: TestClient, db: Session,
                                                 admin: dict[str, str]) -> None:
    user = _with_password(db, role="sales_rep")
    token = _token(client, user.email)
    assert client.get("/api/v1/finance/invoices", headers=_auth(token)).status_code == 403
    client.patch(f"/api/v1/admin/users/{user.id}", headers=admin, json={"role": "finance_analyst"})
    assert client.get("/api/v1/finance/invoices", headers=_auth(token)).status_code == 200


def test_reset_password_unlocks_revokes_and_forces_a_change(client: TestClient, db: Session,
                                                            admin: dict[str, str]) -> None:
    user = _with_password(db)
    token = _token(client, user.email)
    user.locked_until = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
    db.flush()
    r = client.post(f"/api/v1/admin/users/{user.id}/reset-password", headers=admin,
                    json={"temporary_password": "temporary passphrase 2"})
    assert r.status_code == 200 and r.json()["must_change_password"] is True
    assert r.json()["locked_until"] is None
    assert client.get("/api/v1/me", headers=_auth(token)).status_code == 401
    assert _login(client, user.email, "temporary passphrase 2").status_code == 200  # type: ignore[attr-defined]


def test_unlock(client: TestClient, db: Session, admin: dict[str, str]) -> None:
    user = _with_password(db)
    user.locked_until = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
    db.flush()
    assert client.post(f"/api/v1/admin/users/{user.id}/unlock",
                       headers=admin).json()["locked_until"] is None
    assert _login(client, user.email).status_code == 200  # type: ignore[attr-defined]


def test_system_principal_is_not_manageable(client: TestClient, db: Session,
                                            admin: dict[str, str]) -> None:
    system_id = f.user_id(db, "system@flowops.local")
    assert client.patch(f"/api/v1/admin/users/{system_id}", headers=admin,
                        json={"is_active": False}).status_code == 404


def test_admin_actions_are_audited(client: TestClient, db: Session,
                                   admin: dict[str, str]) -> None:
    before = db.scalar(select(AuditLog.id).order_by(AuditLog.id.desc()).limit(1)) or 0
    r = client.post("/api/v1/admin/users", headers=admin, json={
        "email": "audited@acme.example", "display_name": "Audited", "role": "sales_rep",
        "temporary_password": "temporary passphrase 3"})
    uid = r.json()["id"]
    client.patch(f"/api/v1/admin/users/{uid}", headers=admin, json={"role": "sales_manager"})
    rows = db.scalars(select(AuditLog).where(AuditLog.id > before).order_by(AuditLog.id)).all()
    assert [r.action for r in rows] == ["user.create", "user.update"]
    assert rows[1].changes["role"] == {"from": "sales_rep", "to": "sales_manager"}
    assert all("temporary passphrase" not in str(r.changes) for r in rows)


# --- operator command line -----------------------------------------------------------------------

@pytest.fixture
def cli_db(db: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    @contextmanager
    def scope(_engine: object) -> Iterator[Session]:
        yield db
        db.flush()
    monkeypatch.setattr(admin_cli, "session_scope", scope)
    monkeypatch.setenv(admin_cli.PASSWORD_ENV, GOOD)
    return db


def test_cli_creates_the_first_admin(cli_db: Session, client: TestClient,
                                     capsys: pytest.CaptureFixture[str]) -> None:
    assert admin_cli.main(["create-admin", "--email", "Owner@Acme.Example",
                           "--name", "Owner"]) == 0
    assert "created admin owner@acme.example" in capsys.readouterr().out
    body = _login(client, "owner@acme.example").json()  # type: ignore[attr-defined]
    assert body["user"]["role"] == "admin" and body["user"]["must_change_password"] is False


def test_cli_user_reset_unlock_and_list(cli_db: Session, client: TestClient,
                                        capsys: pytest.CaptureFixture[str]) -> None:
    assert admin_cli.main(["create-user", "--email", "ops@acme.example", "--name", "Ops",
                           "--role", "support_agent"]) == 0
    user = cli_db.scalars(select(User).where(User.email == "ops@acme.example")).one()
    assert user.must_change_password is True
    user.locked_until = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
    assert admin_cli.main(["unlock", "--email", "ops@acme.example"]) == 0
    assert user.locked_until is None
    assert admin_cli.main(["reset-password", "--email", "ops@acme.example"]) == 0
    assert user.must_change_password is False             # operator set it, no forced change
    assert admin_cli.main(["list-users"]) == 0
    out = capsys.readouterr().out
    assert "ops@acme.example" in out and "system@flowops.local" not in out


def test_cli_refuses_weak_passwords_and_duplicates(cli_db: Session,
                                                   monkeypatch: pytest.MonkeyPatch,
                                                   capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv(admin_cli.PASSWORD_ENV, "short")
    assert admin_cli.main(["create-admin", "--email", "w@acme.example", "--name", "W"]) == 1
    monkeypatch.setenv(admin_cli.PASSWORD_ENV, GOOD)
    assert admin_cli.main(["create-admin", "--email", "admin@flowops.local", "--name", "A"]) == 1
    assert "already exists" in capsys.readouterr().err


def test_cli_never_takes_a_password_argument() -> None:
    with pytest.raises(SystemExit):
        admin_cli.main(["create-admin", "--email", "a@b.example", "--name", "A",
                        "--password", GOOD])


def test_policies_only_seed_has_no_demo_world(owner_db: Session) -> None:
    from app.seed.loader import seed_policies
    owner_db.execute(text("SAVEPOINT s"))
    assert seed_policies(owner_db) == {}                      # already present: idempotent
    assert owner_db.scalar(select(User.role).where(User.email == "system@flowops.local")) == \
        "system"


def test_audit_listing_shows_sign_in_and_user_events(client: TestClient, db: Session,
                                                    admin: dict[str, str]) -> None:
    """Regression (found by the browser test): the audit list returned 500 once it held
    sign-in or user-management rows, whose approval_required is NULL."""
    user = _with_password(db)
    _login(client, user.email, OTHER)
    client.post("/api/v1/admin/users", headers=admin, json={
        "email": "listed@acme.example", "display_name": "Listed", "role": "sales_rep",
        "temporary_password": "temporary passphrase 4"})
    r = client.get("/api/v1/audit-logs?limit=5", headers=admin)
    assert r.status_code == 200, r.text
    actions = [row["action"] for row in r.json()["items"]]
    assert "user.create" in actions and "auth.login" in actions
    assert all(row["approval_required"] is None for row in r.json()["items"]
               if row["action"] in ("user.create", "auth.login"))
