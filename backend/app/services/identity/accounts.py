"""User accounts: password sign-in, lockout, password changes and admin user management.

Every function here works in the caller's session and does **not** commit; the caller decides.
The one exception in spirit is a failed sign-in: the route commits the failure counter and its
audit row *before* answering 401, otherwise the rollback that follows an error would erase them
and lockout would never trigger.

Security decisions (handbook Ch. 14, docs/architecture/05-security-approvals.md §1):

* One generic error for unknown email, wrong password, no password set, inactive and locked
  accounts, so the endpoint cannot be used to discover which emails exist. The audit log records
  the real reason.
* Lockout: ``login_max_failures`` consecutive wrong passwords lock the account for
  ``login_lockout_minutes``. A correct password during the lock is still refused. Per-IP rate
  limiting on the login route (``app/api/ratelimit.py``) limits guessing across many accounts.
* Revocation: ``token_version`` is bumped on password change, admin reset, sign-out and
  deactivation, which invalidates every access token issued before.
* An admin cannot deactivate or demote their own account (no self-lockout of the last admin),
  and no account can be given the ``system`` role.
"""

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.chain import AuditEvent, append_audit
from app.core.clock import Clock
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthenticatedError,
    ValidationFailedError,
)
from app.core.passwords import (
    check_password_policy,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.core.security import Role
from app.models import User
from app.models.enums import ActorType, AuditOutcome

GENERIC_LOGIN_ERROR = "invalid email or password, or the account is temporarily locked"


@dataclass(frozen=True)
class LoginPolicy:
    max_failures: int
    lockout: dt.timedelta


def _audit(session: Session, clock: Clock, *, action: str, outcome: AuditOutcome,
           actor: User | None, subject: User | None, changes: dict[str, object]) -> None:
    append_audit(session, AuditEvent(
        actor_type=ActorType.USER if actor is not None else ActorType.SYSTEM,
        actor_user_id=actor.id if actor is not None else None,
        action=action, entity_type="user",
        entity_id=subject.id if subject is not None else None,
        outcome=outcome, changes=changes), clock=clock)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def find_user(session: Session, email: str) -> User | None:
    return session.scalars(select(User).where(User.email == normalize_email(email))).one_or_none()


# --- sign-in -----------------------------------------------------------------------------------

def authenticate(session: Session, *, email: str, password: str, clock: Clock,
                 policy: LoginPolicy) -> User:
    """Return the user for a correct email + password, or raise ``UnauthenticatedError``.

    Failures are counted and audited in ``session``; the caller must commit before raising
    the error onward.
    """
    now = clock.now()
    user = find_user(session, email)
    if user is None or user.password_hash is None or user.role == Role.SYSTEM:
        verify_password(password, None)            # same cost as a real check: no timing oracle
        _audit(session, clock, action="auth.login", outcome=AuditOutcome.FAILED, actor=None,
               subject=user, changes={"email": normalize_email(email)[:254],
                                      "reason": "unknown_or_no_password"})
        raise UnauthenticatedError(GENERIC_LOGIN_ERROR)

    locked = user.locked_until is not None and user.locked_until > now
    correct = verify_password(password, user.password_hash)
    if locked or not user.is_active:
        _audit(session, clock, action="auth.login", outcome=AuditOutcome.BLOCKED, actor=None,
               subject=user, changes={"reason": "locked" if locked else "inactive"})
        raise UnauthenticatedError(GENERIC_LOGIN_ERROR)
    if not correct:
        user.failed_logins += 1
        reason = "wrong_password"
        if user.failed_logins >= policy.max_failures:
            user.locked_until = now + policy.lockout
            user.failed_logins = 0
            reason = "wrong_password_locked"
        locked_detail = ({"locked_until": user.locked_until}
                         if reason == "wrong_password_locked" else {})
        _audit(session, clock, action="auth.login", outcome=AuditOutcome.FAILED, actor=None,
               subject=user, changes={"reason": reason, **locked_detail})
        raise UnauthenticatedError(GENERIC_LOGIN_ERROR)

    if user.mfa_enabled_at is None:
        # With two-step sign-in the code step finishes the sign-in (services/identity/mfa.py).
        # Resetting the failure count here would let someone who knows the password re-enter it
        # between wrong codes and never reach the lockout.
        user.failed_logins = 0
        user.locked_until = None
        user.last_login_at = now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)   # upgrade old parameters transparently
    _audit(session, clock, action="auth.login", outcome=AuditOutcome.SUCCEEDED, actor=user,
           subject=user, changes={})
    return user


def change_password(session: Session, user: User, *, current_password: str, new_password: str,
                    clock: Clock) -> User:
    """The user changes their own password; every other session of theirs is signed out."""
    if not verify_password(current_password, user.password_hash):
        _audit(session, clock, action="auth.password_change", outcome=AuditOutcome.FAILED,
               actor=user, subject=user, changes={"reason": "wrong_current_password"})
        # 400, not 401: the caller is signed in; a 401 would make the dashboard sign them out.
        raise ValidationFailedError("the current password is wrong")
    if current_password == new_password:
        raise ValidationFailedError("the new password must differ from the current one")
    _set_password(user, new_password, clock=clock, must_change=False)
    _audit(session, clock, action="auth.password_change", outcome=AuditOutcome.SUCCEEDED,
           actor=user, subject=user, changes={})
    return user


def sign_out_everywhere(session: Session, user: User, *, clock: Clock) -> None:
    user.token_version += 1
    _audit(session, clock, action="auth.logout", outcome=AuditOutcome.SUCCEEDED, actor=user,
           subject=user, changes={})


def _set_password(user: User, password: str, *, clock: Clock, must_change: bool) -> None:
    check_password_policy(password, email=user.email, display_name=user.display_name)
    user.password_hash = hash_password(password)
    user.password_changed_at = clock.now()
    user.must_change_password = must_change
    user.failed_logins = 0
    user.locked_until = None
    user.token_version += 1


# --- admin user management ---------------------------------------------------------------------

ASSIGNABLE_ROLES = frozenset(Role) - {Role.SYSTEM}


def _check_role(role: Role) -> None:
    if role not in ASSIGNABLE_ROLES:
        raise ValidationFailedError("the system role cannot be assigned to an account")


def create_user(session: Session, *, actor: User | None, email: str, display_name: str,
                role: Role, password: str, clock: Clock,
                must_change_password: bool = True) -> User:
    """Create an account with a password. ``actor`` is None only for the command-line bootstrap
    (first admin); then the password is the admin's own and need not be changed at first use."""
    _check_role(role)
    email = normalize_email(email)
    if "@" not in email or len(email) > 254:
        raise ValidationFailedError("a valid email address is required")
    if find_user(session, email) is not None:
        raise ConflictError("an account with this email already exists")
    # Column defaults apply only at INSERT; _set_password increments token_version before that.
    user = User(email=email, display_name=display_name.strip(), role=role, is_active=True,
                token_version=-1, failed_logins=0)
    _set_password(user, password, clock=clock, must_change=must_change_password)   # tv -> 0
    session.add(user)
    session.flush()
    _audit(session, clock, action="user.create", outcome=AuditOutcome.SUCCEEDED, actor=actor,
           subject=user, changes={"email": email, "role": role.value,
                                  "must_change_password": must_change_password})
    return user


def update_user(session: Session, *, actor: User, user_id: int, clock: Clock,
                role: Role | None = None, is_active: bool | None = None,
                display_name: str | None = None) -> User:
    user = get_user(session, user_id)
    changes: dict[str, object] = {}
    if user.id == actor.id and (is_active is False or (role is not None and role != user.role)):
        raise ForbiddenError("you cannot deactivate or change the role of your own account")
    if role is not None and role != user.role:
        _check_role(role)
        changes["role"] = {"from": user.role.value, "to": role.value}
        user.role = role
    if display_name is not None and display_name.strip() != user.display_name:
        changes["display_name"] = display_name.strip()
        user.display_name = display_name.strip()
    if is_active is not None and is_active != user.is_active:
        changes["is_active"] = is_active
        user.is_active = is_active
        if not is_active:
            user.token_version += 1             # signed out at once, not at token expiry
    if changes:
        _audit(session, clock, action="user.update", outcome=AuditOutcome.SUCCEEDED,
               actor=actor, subject=user, changes=changes)
    return user


def reset_password(session: Session, *, actor: User | None, user_id: int, new_password: str,
                   clock: Clock) -> User:
    """Admin sets a temporary password; the user must change it at next sign-in. Unlocks too."""
    user = get_user(session, user_id)
    if user.role == Role.SYSTEM:
        raise ValidationFailedError("the system principal cannot have a password")
    _set_password(user, new_password, clock=clock, must_change=actor is not None)
    _audit(session, clock, action="user.password_reset", outcome=AuditOutcome.SUCCEEDED,
           actor=actor, subject=user, changes={"must_change_password": actor is not None})
    return user


def unlock(session: Session, *, actor: User | None, user_id: int, clock: Clock) -> User:
    user = get_user(session, user_id)
    user.failed_logins = 0
    user.locked_until = None
    _audit(session, clock, action="user.unlock", outcome=AuditOutcome.SUCCEEDED, actor=actor,
           subject=user, changes={})
    return user


def get_user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None or user.role == Role.SYSTEM:
        raise NotFoundError("no such user")
    return user
