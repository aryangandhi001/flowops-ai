"""Self-service password reset by email link (Phase 12, gap P5; owner's decision 2026-11-22).

* ``request_reset``: always looks the same to the caller (the API answers 202 with one message),
  so it never reveals whether an account exists. Active people with a password get a link; at most
  three requests per account per hour (the API also limits each IP like sign-in).
* ``confirm_reset``: the link works once, for 30 minutes. It applies the normal password rules,
  signs out every session (``token_version``) and clears a lockout.

Only the SHA-256 of a token is stored. The email itself is the one place the token exists; the
sender blanks that email's stored body once it is sent (``notifications.outbox.SECRET_KINDS``).
Times are real time (security), not the business clock.
"""

import datetime as dt
import hashlib
import secrets

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ValidationFailedError
from app.core.security import STAFF_ROLES
from app.models import PasswordResetToken, User
from app.models.enums import AuditOutcome
from app.notifications.content import build, link
from app.notifications.outbox import enqueue
from app.services.identity.accounts import _audit, _set_password, find_user, normalize_email

TOKEN_TTL = dt.timedelta(minutes=30)
PER_ACCOUNT_PER_HOUR = 3
INVALID = "this reset link is invalid, already used or expired; ask for a new one"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def request_reset(session: Session, *, email: str, ip: str | None, clock: Clock,
                  settings: Settings) -> None:
    now = clock.now()
    user = find_user(session, email)
    if (user is None or not user.is_active or user.password_hash is None
            or user.role not in STAFF_ROLES):
        _audit(session, clock, action="auth.password_reset_request", outcome=AuditOutcome.FAILED,
               actor=None, subject=user, changes={"email": normalize_email(email)[:254],
                                                  "reason": "no_active_account_with_password"})
        return
    recent = session.scalar(select(func.count()).select_from(PasswordResetToken).where(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.created_at >= now - dt.timedelta(hours=1))) or 0
    if recent >= PER_ACCOUNT_PER_HOUR:
        _audit(session, clock, action="auth.password_reset_request", outcome=AuditOutcome.BLOCKED,
               actor=None, subject=user, changes={"reason": "too_many_requests"})
        return
    token = secrets.token_urlsafe(32)
    row = PasswordResetToken(user_id=user.id, token_hash=token_hash(token),
                             expires_at=now + TOKEN_TTL, requested_ip=(ip or "")[:64] or None)
    session.add(row)
    session.flush()
    url = link(settings.public_url, f"/reset-password?token={token}")
    enqueue(session, kind="password_reset", key=f"password_reset:{row.id}", user=user,
            email=user.email, now=now, content=build(
                "Reset your FlowOps password",
                [f"Someone asked to reset the password of the FlowOps account {user.email}.",
                 "Use the link below within 30 minutes to choose a new password. It works once, "
                 "and every device signed in to your account is signed out.",
                 "If you did not ask for this, ignore this email: your password stays the same."],
                ("Choose a new password", url),
                footer="Sent because a password reset was requested on the FlowOps sign-in page."))
    _audit(session, clock, action="auth.password_reset_request", outcome=AuditOutcome.SUCCEEDED,
           actor=None, subject=user, changes={"expires_at": row.expires_at})


def confirm_reset(session: Session, *, token: str, new_password: str, clock: Clock) -> User:
    now = clock.now()
    row = session.scalars(select(PasswordResetToken).where(
        PasswordResetToken.token_hash == token_hash(token)).with_for_update()).one_or_none()
    user = session.get(User, row.user_id) if row is not None else None
    if row is None or user is None or row.used_at is not None or row.expires_at <= now \
            or not user.is_active:
        _audit(session, clock, action="auth.password_reset", outcome=AuditOutcome.FAILED,
               actor=None, subject=user, changes={"reason": "invalid_used_or_expired"})
        raise ValidationFailedError(INVALID)
    _set_password(user, new_password, clock=clock, must_change=False)   # policy, sessions, lockout
    row.used_at = now
    session.execute(update(PasswordResetToken).where(               # other open links die too
        PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now))
    _audit(session, clock, action="auth.password_reset", outcome=AuditOutcome.SUCCEEDED,
           actor=user, subject=user, changes={})
    return user
