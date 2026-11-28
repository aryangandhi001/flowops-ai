"""Two-step sign-in with an authenticator app (TOTP, RFC 6238), Phase 13 gap P11.

**The secret is derived, not stored.** ``secret = HMAC-SHA256(FLOWOPS_MFA_KEY, "totp:<user id>:
<nonce>")[:20]``. The database keeps only the random nonce of the current enrolment, so a copy of
the database yields no codes; the key lives in ``deploy/.env``. Rotating the key ends every
enrolment (RUNBOOK).

**Codes.** Six digits, 30-second steps, HMAC-SHA1 (what every authenticator app uses by default).
A code from the step before or after is accepted (clock drift); a code whose step is not later
than ``users.mfa_last_step`` is refused, so a code cannot be replayed. Wrong codes count towards
the same lockout as wrong passwords.

**Recovery codes.** Ten one-time codes of 80 random bits, shown once; only their SHA-256 is kept
(a fast hash is enough at that entropy). A new set revokes the old one.

**Revocation.** Turning MFA on (or off, or an admin reset) bumps ``token_version``: every session
issued before is signed out. Together with the gate in ``api/deps.py`` (roles that must use MFA can
do nothing else until they enrol), any session of an enrolled user came through the code step.
"""

import base64
import datetime as dt
import hashlib
import hmac
import re
import secrets
import struct
from dataclasses import dataclass
from urllib.parse import quote

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ConflictError, UnauthenticatedError, ValidationFailedError
from app.models import MfaRecoveryCode, User
from app.models.enums import AuditOutcome
from app.services.identity.accounts import LoginPolicy, _audit, get_user

STEP_SECONDS = 30
DIGITS = 6
DRIFT_STEPS = 1
RECOVERY_CODE_COUNT = 10
ISSUER = "FlowOps"
WRONG_CODE = "that code is not right; check that your phone's time is set automatically"


@dataclass(frozen=True)
class Enrolment:
    secret: str          # base32, for typing into the app by hand
    otpauth_uri: str     # for the QR code


# --- the arithmetic -----------------------------------------------------------------------------

def derive_secret(key: bytes, user_id: int, nonce: str) -> bytes:
    return hmac.new(key, f"totp:{user_id}:{nonce}".encode(), hashlib.sha256).digest()[:20]


def base32(secret: bytes) -> str:
    return base64.b32encode(secret).decode("ascii").rstrip("=")


def totp(secret: bytes, step: int, digits: int = DIGITS) -> str:
    """RFC 6238 (HOTP of the step counter, RFC 4226 dynamic truncation)."""
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFF_FFFF
    return str(value % 10**digits).zfill(digits)


def step_at(moment: dt.datetime) -> int:
    return int(moment.timestamp()) // STEP_SECONDS


def otpauth_uri(email: str, secret_b32: str) -> str:
    label = f"{quote(ISSUER)}:{quote(email, safe='@')}"     # Key URI format: Issuer:account
    return (f"otpauth://totp/{label}?secret={secret_b32}&issuer={quote(ISSUER)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}")


def _matching_step(secret: bytes, code: str, now: dt.datetime, last_step: int | None) -> int | None:
    code = re.sub(r"\s", "", code)
    if not re.fullmatch(rf"\d{{{DIGITS}}}", code):
        return None
    current = step_at(now)
    for step in (current, current - DRIFT_STEPS, current + DRIFT_STEPS):
        if last_step is not None and step <= last_step:
            continue                                   # already used: no replay
        if hmac.compare_digest(totp(secret, step), code):
            return step
    return None


def normalize_recovery_code(code: str) -> str:
    return re.sub(r"[^A-Z2-7]", "", code.upper())


def _recovery_hash(code: str) -> str:
    return hashlib.sha256(normalize_recovery_code(code).encode("ascii")).hexdigest()


def _new_recovery_code() -> str:
    raw = base32(secrets.token_bytes(10))             # 80 bits -> 16 base32 characters
    return "-".join(raw[i:i + 4] for i in range(0, 16, 4))


# --- state ----------------------------------------------------------------------------------------

def is_enabled(user: User) -> bool:
    return user.mfa_enabled_at is not None


def is_required(user: User, settings: Settings) -> bool:
    return user.role.value in settings.mfa_roles


def _secret(user: User, settings: Settings) -> bytes:
    if user.mfa_nonce is None:
        raise ValidationFailedError("start the two-step sign-in set-up first")
    return derive_secret(settings.mfa_key_bytes, user.id, user.mfa_nonce)


def remaining_recovery_codes(session: Session, user: User) -> int:
    return session.scalar(select(func.count()).select_from(MfaRecoveryCode).where(
        MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None),
        MfaRecoveryCode.revoked_at.is_(None))) or 0


def _revoke_recovery_codes(session: Session, user: User, now: dt.datetime) -> None:
    session.execute(update(MfaRecoveryCode).where(
        MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None),
        MfaRecoveryCode.revoked_at.is_(None)).values(revoked_at=now))


def _issue_recovery_codes(session: Session, user: User, now: dt.datetime) -> list[str]:
    _revoke_recovery_codes(session, user, now)
    codes = [_new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
    session.add_all(MfaRecoveryCode(user_id=user.id, code_hash=_recovery_hash(c)) for c in codes)
    session.flush()
    return codes


def _clear(user: User) -> None:
    user.mfa_nonce = None
    user.mfa_enabled_at = None
    user.mfa_last_step = None


# --- enrolment ------------------------------------------------------------------------------------

def begin_enrolment(session: Session, user: User, *, settings: Settings,
                    clock: Clock) -> Enrolment:
    """A fresh secret for the user to add to their app; nothing changes until it is confirmed."""
    if is_enabled(user):
        raise ConflictError("two-step sign-in is already on for this account")
    user.mfa_nonce = secrets.token_hex(16)
    user.mfa_last_step = None
    secret = base32(_secret(user, settings))
    _audit(session, clock, action="auth.mfa_enrol_start", outcome=AuditOutcome.SUCCEEDED,
           actor=user, subject=user, changes={})
    return Enrolment(secret=secret, otpauth_uri=otpauth_uri(user.email, secret))


def confirm_enrolment(session: Session, user: User, *, code: str, settings: Settings,
                      clock: Clock) -> list[str]:
    """Turn MFA on with one code from the app; returns the recovery codes (shown once). Every
    other session of the user is signed out."""
    if is_enabled(user):
        raise ConflictError("two-step sign-in is already on for this account")
    now = clock.now()
    step = _matching_step(_secret(user, settings), code, now, None)
    if step is None:
        _audit(session, clock, action="auth.mfa_enable", outcome=AuditOutcome.FAILED,
               actor=user, subject=user, changes={"reason": "wrong_code"})
        raise ValidationFailedError(WRONG_CODE)
    user.mfa_enabled_at = now
    user.mfa_last_step = step
    codes = _issue_recovery_codes(session, user, now)
    user.token_version += 1
    _audit(session, clock, action="auth.mfa_enable", outcome=AuditOutcome.SUCCEEDED,
           actor=user, subject=user, changes={"recovery_codes": len(codes)})
    return codes


# --- sign-in --------------------------------------------------------------------------------------

def verify_sign_in(session: Session, user: User, *, code: str | None, recovery_code: str | None,
                   settings: Settings, clock: Clock, policy: LoginPolicy) -> str:
    """Second step of sign-in. Returns the method used (``totp`` or ``recovery_code``) or raises
    ``UnauthenticatedError``. Failures are counted and audited in ``session``: the caller commits
    before raising onward (as for ``authenticate``)."""
    now = clock.now()
    if not user.is_active or not is_enabled(user) or user.password_hash is None:
        raise UnauthenticatedError("sign in again")
    if user.locked_until is not None and user.locked_until > now:
        _audit(session, clock, action="auth.mfa_verify", outcome=AuditOutcome.BLOCKED,
               actor=None, subject=user, changes={"reason": "locked"})
        raise UnauthenticatedError("too many wrong codes: the account is locked for a while; "
                                   "try again later or ask an administrator to unlock it")
    method: str | None = None
    if code:
        step = _matching_step(_secret(user, settings), code, now, user.mfa_last_step)
        if step is not None:
            user.mfa_last_step = step
            method = "totp"
    elif recovery_code:
        row = session.scalars(select(MfaRecoveryCode).where(
            MfaRecoveryCode.user_id == user.id,
            MfaRecoveryCode.code_hash == _recovery_hash(recovery_code),
            MfaRecoveryCode.used_at.is_(None), MfaRecoveryCode.revoked_at.is_(None))
            .with_for_update()).one_or_none()
        if row is not None:
            row.used_at = now
            method = "recovery_code"
    if method is None:
        user.failed_logins += 1
        reason = "wrong_code"
        if user.failed_logins >= policy.max_failures:
            user.locked_until = now + policy.lockout
            user.failed_logins = 0
            reason = "wrong_code_locked"
        _audit(session, clock, action="auth.mfa_verify", outcome=AuditOutcome.FAILED,
               actor=None, subject=user, changes={"reason": reason})
        raise UnauthenticatedError("that code is not right" if code or recovery_code
                                   else "enter the code from your authenticator app")
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    changes: dict[str, object] = {"method": method}
    if method == "recovery_code":
        changes["recovery_codes_left"] = remaining_recovery_codes(session, user)
    _audit(session, clock, action="auth.mfa_verify", outcome=AuditOutcome.SUCCEEDED,
           actor=user, subject=user, changes=changes)
    return method


# --- managing it afterwards -----------------------------------------------------------------------

def _require_current_code(session: Session, user: User, code: str, *, settings: Settings,
                          clock: Clock, action: str) -> None:
    if not is_enabled(user):
        raise ValidationFailedError("two-step sign-in is not on for this account")
    step = _matching_step(_secret(user, settings), code, clock.now(), user.mfa_last_step)
    if step is None:
        _audit(session, clock, action=action, outcome=AuditOutcome.FAILED, actor=user,
               subject=user, changes={"reason": "wrong_code"})
        raise ValidationFailedError(WRONG_CODE)
    user.mfa_last_step = step


def regenerate_recovery_codes(session: Session, user: User, *, code: str, settings: Settings,
                              clock: Clock) -> list[str]:
    _require_current_code(session, user, code, settings=settings, clock=clock,
                          action="auth.mfa_recovery_codes")
    codes = _issue_recovery_codes(session, user, clock.now())
    _audit(session, clock, action="auth.mfa_recovery_codes", outcome=AuditOutcome.SUCCEEDED,
           actor=user, subject=user, changes={"recovery_codes": len(codes)})
    return codes


def disable(session: Session, user: User, *, code: str, settings: Settings, clock: Clock) -> None:
    """The user turns MFA off (not allowed for roles that must use it). Signs out everywhere."""
    if is_required(user, settings):
        raise ValidationFailedError("your role must use two-step sign-in; it cannot be turned off")
    _require_current_code(session, user, code, settings=settings, clock=clock,
                          action="auth.mfa_disable")
    _clear(user)
    _revoke_recovery_codes(session, user, clock.now())
    user.token_version += 1
    _audit(session, clock, action="auth.mfa_disable", outcome=AuditOutcome.SUCCEEDED,
           actor=user, subject=user, changes={})


def admin_reset(session: Session, *, actor: User | None, user_id: int, clock: Clock) -> User:
    """Lost phone: an admin (or the server CLI, ``actor=None``) clears the user's MFA. The user is
    signed out everywhere and, if their role requires it, sets it up again at next sign-in."""
    user = get_user(session, user_id)
    was_on = is_enabled(user)
    _clear(user)
    _revoke_recovery_codes(session, user, clock.now())
    user.token_version += 1
    _audit(session, clock, action="user.mfa_reset", outcome=AuditOutcome.SUCCEEDED, actor=actor,
           subject=user, changes={"was_enabled": was_on})
    return user
