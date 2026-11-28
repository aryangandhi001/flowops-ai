"""Two-step sign-in (Phase 13, gap P11): RFC 6238 codes, a derived secret that is never stored,
replay and lockout protection, recovery codes, the set-up gate for approvers and admins, and the
admin reset. Every flow leaves an audit chain that still verifies."""

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_session, get_unit_session
from app.audit.chain import verify_chain
from app.core.clock import SystemClock
from app.core.config import MFA_DEFAULT_ROLES, Settings, get_settings
from app.core.passwords import hash_password
from app.core.security import create_access_token, create_mfa_ticket
from app.main import create_app
from app.models import AuditLog, MfaRecoveryCode, User
from app.services.identity import mfa

AGENT = "support.agent1@flowops.local"          # a role that may use MFA but need not
MANAGER = "finance.manager1@flowops.local"      # an approver: must use MFA when enforced
ADMIN = "admin@flowops.local"
PASSWORD = "a long enough test passphrase 9"


def _user(db: Session, email: str) -> User:
    return db.scalars(select(User).where(User.email == email)
                      .execution_options(populate_existing=True)).one()


def _with_password(db: Session, email: str) -> User:
    user = _user(db, email)
    user.password_hash = hash_password(PASSWORD)
    user.must_change_password = False
    db.flush()
    return user


def _bearer(user: User) -> dict[str, str]:
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=get_settings(), clock=SystemClock(),
                                token_version=user.token_version)
    return {"Authorization": f"Bearer {token}"}


def _secret(user: User) -> bytes:
    assert user.mfa_nonce is not None
    return mfa.derive_secret(get_settings().mfa_key_bytes, user.id, user.mfa_nonce)


def _code(user: User, offset: int = 0) -> str:
    return mfa.totp(_secret(user), mfa.step_at(dt.datetime.now(dt.UTC)) + offset)


def _enable(db: Session, user: User) -> list[str]:
    """Turn MFA on through the service (as the set-up page would), returning recovery codes."""
    clock = SystemClock()
    mfa.begin_enrolment(db, user, settings=get_settings(), clock=clock)
    codes = mfa.confirm_enrolment(db, user, code=_code(user), settings=get_settings(),
                                  clock=clock)
    db.flush()
    return codes


def _login(client: TestClient, email: str, password: str = PASSWORD) -> Any:
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


@pytest.fixture
def enforced(db: Session, settings: Settings) -> Iterator[TestClient]:
    """An API client with production's rule: approvers and admins must use MFA."""
    cfg = settings.model_copy(update={"mfa_required_roles": ",".join(sorted(MFA_DEFAULT_ROLES))})
    app = create_app(cfg)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_unit_session] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    with TestClient(app) as client:
        yield client


# --- the arithmetic ------------------------------------------------------------------------------

@pytest.mark.parametrize(("unix_time", "expected"), [
    (59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"),
    (1234567890, "89005924"), (2000000000, "69279037"), (20000000000, "65353130"),
])
def test_totp_matches_the_rfc_6238_test_vectors(unix_time: int, expected: str) -> None:
    assert mfa.totp(b"12345678901234567890", unix_time // 30, digits=8) == expected


def test_the_secret_is_derived_never_stored(db: Session) -> None:
    user = _user(db, AGENT)
    enrolment = mfa.begin_enrolment(db, user, settings=get_settings(), clock=SystemClock())
    assert enrolment.secret == mfa.base32(_secret(user))
    assert enrolment.otpauth_uri.startswith("otpauth://totp/FlowOps:")
    assert f"secret={enrolment.secret}" in enrolment.otpauth_uri
    stored = {c: getattr(user, c) for c in ("mfa_nonce", "mfa_enabled_at", "mfa_last_step")}
    assert enrolment.secret not in str(stored) and stored["mfa_enabled_at"] is None
    other_key = mfa.derive_secret(b"another key", user.id, user.mfa_nonce or "")
    assert other_key != _secret(user)                       # the key, not the row, is the secret


# --- enrolment and sign-in ------------------------------------------------------------------------

def test_enrol_then_sign_in_with_a_code(client: TestClient, db: Session) -> None:
    user = _with_password(db, AGENT)
    old = _bearer(user)
    setup = client.post("/api/v1/auth/mfa/setup", headers=old)
    assert setup.status_code == 200, setup.text
    wrong = client.post("/api/v1/auth/mfa/confirm", headers=old, json={"code": "000000"})
    assert wrong.status_code == 400
    confirm = client.post("/api/v1/auth/mfa/confirm", headers=old, json={"code": _code(user)})
    assert confirm.status_code == 200, confirm.text
    body = confirm.json()
    assert len(body["recovery_codes"]) == 10 and body["user"]["mfa_enabled"] is True
    assert client.get("/api/v1/me", headers=old).status_code == 401      # older sessions end
    fresh = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.get("/api/v1/me", headers=fresh).status_code == 200

    challenge = _login(client, AGENT)
    assert challenge.status_code == 200 and challenge.json()["mfa_required"] is True
    assert "access_token" not in challenge.json()
    ticket = challenge.json()["ticket"]
    # Codes by the step the server recorded, not the wall clock: a 30 s boundary can pass
    # during the test.
    confirmed = _user(db, AGENT).mfa_last_step
    assert confirmed is not None
    replay, nxt = mfa.totp(_secret(user), confirmed), mfa.totp(_secret(user), confirmed + 1)
    used = client.post("/api/v1/auth/mfa/verify", json={"ticket": ticket, "code": replay})
    assert used.status_code == 401                 # the confirm step already used this code
    ok = client.post("/api/v1/auth/mfa/verify", json={"ticket": ticket, "code": nxt})
    assert ok.status_code == 200, ok.text
    assert ok.json()["access_token"]
    again = client.post("/api/v1/auth/mfa/verify", json={"ticket": ticket, "code": nxt})
    assert again.status_code == 401                # replay of the same step
    assert verify_chain(db).ok


def test_wrong_codes_lock_the_account_and_the_password_cannot_reset_the_count(
        client: TestClient, db: Session, settings: Settings) -> None:
    user = _with_password(db, AGENT)
    _enable(db, user)
    for _ in range(settings.login_max_failures - 1):
        ticket = _login(client, AGENT).json()["ticket"]  # the password again, between codes
        r = client.post("/api/v1/auth/mfa/verify", json={"ticket": ticket, "code": "123456"})
        assert r.status_code == 401
    assert _user(db, AGENT).failed_logins == settings.login_max_failures - 1
    ticket = _login(client, AGENT).json()["ticket"]
    client.post("/api/v1/auth/mfa/verify", json={"ticket": ticket, "code": "123456"})
    assert _user(db, AGENT).locked_until is not None
    blocked = client.post("/api/v1/auth/mfa/verify", json={"ticket": ticket,
                                                           "code": _code(user, 1)})
    assert blocked.status_code == 401 and "locked" in blocked.json()["detail"]


def test_a_recovery_code_works_once(client: TestClient, db: Session) -> None:
    user = _with_password(db, AGENT)
    codes = _enable(db, user)
    ticket = _login(client, AGENT).json()["ticket"]
    first = client.post("/api/v1/auth/mfa/verify",
                        json={"ticket": ticket, "recovery_code": codes[0].lower()})
    assert first.status_code == 200, first.text
    ticket = _login(client, AGENT).json()["ticket"]
    second = client.post("/api/v1/auth/mfa/verify",
                         json={"ticket": ticket, "recovery_code": codes[0]})
    assert second.status_code == 401
    assert mfa.remaining_recovery_codes(db, _user(db, AGENT)) == 9
    stored = db.scalars(select(MfaRecoveryCode.code_hash).where(
        MfaRecoveryCode.user_id == user.id)).all()
    assert all(c not in stored for c in codes)                  # only hashes are kept


def test_new_recovery_codes_revoke_the_old_set(db: Session) -> None:
    user = _with_password(db, AGENT)
    old = _enable(db, user)
    new = mfa.regenerate_recovery_codes(db, user, code=_code(user, 1), settings=get_settings(),
                                        clock=SystemClock())
    assert set(new).isdisjoint(old) and mfa.remaining_recovery_codes(db, user) == 10


def test_a_ticket_is_not_a_session_and_dies_with_the_token_version(
        client: TestClient, db: Session) -> None:
    user = _with_password(db, AGENT)
    _enable(db, user)
    ticket = _login(client, AGENT).json()["ticket"]
    assert client.get("/api/v1/me", headers={"Authorization": f"Bearer {ticket}"}
                      ).status_code == 401
    session_token = _bearer(user)["Authorization"].removeprefix("Bearer ")
    assert client.post("/api/v1/auth/mfa/verify", json={"ticket": session_token,
                                                        "code": _code(user, 1)}).status_code == 401
    stale = create_mfa_ticket(user_id=user.id, token_version=user.token_version - 1,
                              settings=get_settings(), clock=SystemClock())
    assert client.post("/api/v1/auth/mfa/verify", json={"ticket": stale,
                                                        "code": _code(user, 1)}).status_code == 401


def test_accounts_without_mfa_sign_in_as_before(client: TestClient, db: Session) -> None:
    _with_password(db, AGENT)
    r = _login(client, AGENT)
    assert r.status_code == 200 and r.json()["access_token"]
    assert r.json()["user"]["mfa_enabled"] is False


# --- who must use it ------------------------------------------------------------------------------

def test_approvers_can_do_nothing_until_they_enrol(enforced: TestClient, db: Session) -> None:
    manager = _with_password(db, MANAGER)
    headers = _bearer(manager)
    blocked = enforced.get("/api/v1/approvals", headers=headers)
    assert blocked.status_code == 403 and blocked.json()["code"] == "MFA_SETUP_REQUIRED"
    me = enforced.get("/api/v1/me", headers=headers).json()
    assert me["mfa_required"] is True and me["mfa_enabled"] is False
    assert enforced.post("/api/v1/auth/mfa/setup", headers=headers).status_code == 200
    done = enforced.post("/api/v1/auth/mfa/confirm", headers=headers,
                         json={"code": _code(_user(db, MANAGER))})
    assert done.status_code == 200, done.text
    fresh = {"Authorization": f"Bearer {done.json()['access_token']}"}
    assert enforced.get("/api/v1/approvals", headers=fresh).status_code == 200


def test_a_new_approver_changes_the_temporary_password_then_sets_up_mfa(
        enforced: TestClient, db: Session) -> None:
    """Regression (CI run 46128308205): the two gates must not refuse each other's route."""
    manager = _with_password(db, MANAGER)
    manager.must_change_password = True
    db.flush()
    headers = _bearer(manager)
    blocked = enforced.get("/api/v1/approvals", headers=headers)
    assert blocked.json()["code"] == "PASSWORD_CHANGE_REQUIRED"          # the password first
    changed = enforced.post("/api/v1/auth/change-password", headers=headers,
                            json={"current_password": PASSWORD,
                                  "new_password": "the manager's own passphrase"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["user"]["mfa_required"] is True
    fresh = {"Authorization": f"Bearer {changed.json()['access_token']}"}
    gated = enforced.get("/api/v1/approvals", headers=fresh)
    assert gated.json()["code"] == "MFA_SETUP_REQUIRED"                  # then MFA
    assert enforced.post("/api/v1/auth/mfa/setup", headers=fresh).status_code == 200


def test_roles_that_need_not_use_mfa_are_not_gated(enforced: TestClient, db: Session) -> None:
    agent = _with_password(db, AGENT)
    assert enforced.get("/api/v1/me", headers=_bearer(agent)).json()["mfa_required"] is False
    r = enforced.get("/api/v1/approvals", headers=_bearer(agent))
    assert r.status_code == 200 or r.json().get("code") != "MFA_SETUP_REQUIRED"


def test_only_optional_users_may_turn_it_off(enforced: TestClient, db: Session) -> None:
    manager = _with_password(db, MANAGER)
    _enable(db, manager)
    refused = enforced.post("/api/v1/auth/mfa/disable", headers=_bearer(manager),
                            json={"code": _code(manager, 1)})
    assert refused.status_code == 400 and "cannot be turned off" in refused.json()["detail"]
    agent = _with_password(db, AGENT)
    _enable(db, agent)
    before = agent.token_version
    off = enforced.post("/api/v1/auth/mfa/disable", headers=_bearer(agent),
                        json={"code": _code(agent, 1)})
    assert off.status_code == 200, off.text
    agent = _user(db, AGENT)
    assert agent.mfa_enabled_at is None and agent.token_version == before + 1


def test_production_requires_approvers_and_admins_by_default(settings: Settings) -> None:
    assert settings.mfa_roles == frozenset()                     # dev/test: nobody by default
    prod = settings.model_copy(update={"env": "prod"})
    assert prod.mfa_roles == MFA_DEFAULT_ROLES == {"admin", "finance_manager", "sales_manager"}
    narrowed = settings.model_copy(update={"mfa_required_roles": "admin"})
    assert narrowed.mfa_roles == {"admin"}


# --- lost phone -----------------------------------------------------------------------------------

def test_an_admin_resets_a_lost_phone(client: TestClient, db: Session) -> None:
    manager = _with_password(db, MANAGER)
    _enable(db, manager)
    old_session = _bearer(manager)
    admin = _user(db, ADMIN)
    r = client.post(f"/api/v1/admin/users/{manager.id}/reset-mfa", headers=_bearer(admin))
    assert r.status_code == 200, r.text
    assert r.json()["mfa_enabled"] is False
    assert client.get("/api/v1/me", headers=old_session).status_code == 401   # signed out
    assert mfa.remaining_recovery_codes(db, _user(db, MANAGER)) == 0
    row = db.scalars(select(AuditLog).where(AuditLog.action == "user.mfa_reset")
                     .order_by(AuditLog.id.desc())).first()
    assert row is not None and row.actor_user_id == admin.id
    assert verify_chain(db).ok


def test_the_server_cli_reset_works_without_an_admin(db: Session) -> None:
    manager = _with_password(db, MANAGER)
    _enable(db, manager)
    mfa.admin_reset(db, actor=None, user_id=manager.id, clock=SystemClock())   # app.admin path
    assert _user(db, MANAGER).mfa_enabled_at is None
