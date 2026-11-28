"""Forgot password by email link (Phase 12, gap P5): enumeration-safe, single use, 30 minutes,
sessions revoked, lockout cleared, audited, and the link never stays in the database."""

import datetime as dt
import re
from collections.abc import Sequence
from email.message import EmailMessage
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.ratelimit import RateLimiter
from app.core.clock import SystemClock
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.models import AuditLog, Notification, PasswordResetToken, User
from app.notifications.sender import send_due
from app.services.identity.password_reset import token_hash

AGENT = "support.agent1@flowops.local"
NEW = "a brand new long passphrase 7"
CONFIRM = "/api/v1/auth/password-reset/confirm"


def _user(db: Session, email: str = AGENT) -> User:
    return db.scalars(select(User).where(User.email == email)
                      .execution_options(populate_existing=True)).one()


def _ask(client: TestClient, email: str) -> Any:
    return client.post("/api/v1/auth/password-reset/request", json={"email": email})


def _token(db: Session, user: User) -> str:
    email = db.scalars(select(Notification).where(Notification.kind == "password_reset",
                                                  Notification.recipient_user_id == user.id)
                       .order_by(Notification.id.desc())).first()
    assert email is not None
    match = re.search(r"/reset-password\?token=([\w-]+)", email.body_text)
    assert match, email.body_text
    return match.group(1)


@pytest.fixture
def with_password(db: Session) -> User:
    """The seeded agent with a password (the seed world signs in with development tokens)."""
    from app.core.passwords import hash_password
    user = _user(db)
    user.password_hash = hash_password("the old long passphrase 1")
    db.flush()
    return user


def test_the_answer_never_tells_whether_an_account_exists(client: TestClient, db: Session,
                                                          with_password: User) -> None:
    known, unknown = _ask(client, AGENT), _ask(client, "nobody@example.com")
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert db.scalar(select(Notification.id).where(
        Notification.recipient_email == "nobody@example.com")) is None


def test_reset_end_to_end(client: TestClient, db: Session, with_password: User) -> None:
    old_token = create_access_token(user_id=with_password.id, email=AGENT, role=with_password.role,
                                    settings=get_settings(), clock=SystemClock(),
                                    token_version=with_password.token_version)
    with_password.failed_logins, with_password.locked_until = 3, dt.datetime.now(dt.UTC) + \
        dt.timedelta(minutes=10)
    db.flush()
    assert _ask(client, AGENT).status_code == 202
    token = _token(db, with_password)
    stored = db.scalars(select(PasswordResetToken).where(
        PasswordResetToken.user_id == with_password.id)).one()
    assert stored.token_hash == token_hash(token) and token not in stored.token_hash

    r = client.post(CONFIRM, json={"token": token, "new_password": NEW})
    assert r.status_code == 200, r.text
    user = _user(db)
    assert user.locked_until is None and user.failed_logins == 0
    login = client.post("/api/v1/auth/login", json={"email": AGENT, "password": NEW})
    assert login.status_code == 200, login.text
    stale = client.get("/api/v1/me", headers={"Authorization": f"Bearer {old_token}"})
    assert stale.status_code == 401
    again = client.post("/api/v1/auth/password-reset/confirm",
                        json={"token": token, "new_password": "yet another long passphrase"})
    assert again.status_code == 400 and "already used or expired" in again.json()["detail"]
    actions = set(db.scalars(select(AuditLog.action).where(AuditLog.entity_type == "user",
                                                           AuditLog.entity_id == str(user.id))))
    assert {"auth.password_reset_request", "auth.password_reset"} <= actions


def test_an_expired_link_is_refused(client: TestClient, db: Session, with_password: User) -> None:
    _ask(client, AGENT)
    token = _token(db, with_password)
    row = db.scalars(select(PasswordResetToken).where(
        PasswordResetToken.token_hash == token_hash(token))).one()
    row.expires_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    db.flush()
    r = client.post(CONFIRM, json={"token": token, "new_password": NEW})
    assert r.status_code == 400


def test_a_weak_password_keeps_the_link_usable(client: TestClient, db: Session,
                                               with_password: User) -> None:
    _ask(client, AGENT)
    token = _token(db, with_password)
    weak = client.post("/api/v1/auth/password-reset/confirm",
                       json={"token": token, "new_password": "password123"})
    assert weak.status_code in (400, 422)
    ok = client.post(CONFIRM, json={"token": token, "new_password": NEW})
    assert ok.status_code == 200, ok.text


def test_three_requests_an_hour_per_account(client: TestClient, db: Session,
                                            with_password: User) -> None:
    for _ in range(5):
        assert _ask(client, AGENT).status_code == 202
    count = len(db.scalars(select(PasswordResetToken).where(
        PasswordResetToken.user_id == with_password.id)).all())
    assert count == 3


def test_people_without_a_password_or_inactive_get_nothing(client: TestClient, db: Session) -> None:
    user = _user(db)
    user.password_hash = None                   # development sign-in only
    db.flush()
    _ask(client, AGENT)
    assert db.scalar(select(PasswordResetToken.id).where(
        PasswordResetToken.user_id == user.id)) is None


def test_the_link_is_removed_from_the_outbox_once_sent(client: TestClient, db: Session,
                                                       with_password: User,
                                                       settings: Settings) -> None:
    _ask(client, AGENT)
    token = _token(db, with_password)
    db.commit()

    class Sink:
        def send(self, messages: Sequence[EmailMessage]) -> list[str | None]:
            self.messages = list(messages)
            return [None for _ in messages]

    sink = Sink()
    send_due(db, sink, now=dt.datetime.now(dt.UTC) + dt.timedelta(seconds=5), settings=settings)
    assert any(token in m.get_body(("plain",)).get_content() for m in sink.messages)  # type: ignore[union-attr]
    stored = db.scalars(select(Notification).where(Notification.kind == "password_reset")).one()
    assert token not in stored.body_text and token not in stored.body_html


def test_reset_endpoints_share_the_sign_in_budget(settings: Settings) -> None:
    limiter = RateLimiter(store=None, settings=settings)  # type: ignore[arg-type]
    for path in ("/api/v1/auth/password-reset/request", "/api/v1/auth/password-reset/confirm"):
        limit = limiter.classify("POST", path)
        assert limit is not None and limit.name == "login"


def test_the_sign_in_page_offers_it_only_with_email(client: TestClient, settings: Settings) -> None:
    assert client.get("/api/v1/auth/config").json()["password_reset"] is False
    configured = settings.model_copy(update={"smtp_host": "smtp.example.in",
                                             "smtp_from": "ops@example.in"})
    assert configured.email_enabled
