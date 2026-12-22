"""FastAPI dependencies: settings, clock, database session, current user, permission checks.

Dependencies are how the API layer receives its collaborators. Tests replace them through
``app.dependency_overrides`` (a frozen clock, a session bound to a rolled-back transaction),
without patching any module.
"""

from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.clock import Clock, FrozenClock, SystemClock
from app.core.config import Settings, get_settings
from app.core.errors import (
    ForbiddenError,
    MfaSetupRequiredError,
    PasswordChangeRequiredError,
    UnauthenticatedError,
)
from app.core.security import Permission, Role, decode_access_token, has_permission
from app.database.session import get_engine, make_session_factory
from app.demo.access import check_guest_route, route_template
from app.models import User

_bearer = HTTPBearer(auto_error=False)   # we raise our own 401 in problem+json form


def get_clock(request: Request) -> Clock:
    """The real clock, or the dev/test ``FLOWOPS_FROZEN_NOW`` (refused in prod by Settings)."""
    frozen = request.app.state.settings.frozen_now
    return FrozenClock(frozen) if frozen is not None else SystemClock()


def get_session(request: Request) -> Iterator[Session]:
    """One session and one transaction per request: commit on success, roll back on error."""
    settings: Settings = request.app.state.settings
    session = make_session_factory(get_engine("app", test=settings.env == "test"))()
    try:
        with session.begin():
            yield session
    finally:
        session.close()


def get_unit_session(request: Request) -> Iterator[Session]:
    """A session *without* an open transaction block, for code that owns its own commits (the
    ToolExecutor commits once per tool call; direct actions commit the run row around it)."""
    settings: Settings = request.app.state.settings
    session = make_session_factory(get_engine("app", test=settings.env == "test"))()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[Session, Depends(get_session)]
ClockDep = Annotated[Clock, Depends(get_clock)]
UnitSessionDep = Annotated[Session, Depends(get_unit_session)]


# While ``must_change_password`` is set (new account, admin reset) only these paths answer.
PASSWORD_CHANGE_PATHS = frozenset({"/api/v1/me", "/api/v1/auth/change-password",
                                   "/api/v1/auth/logout"})


# Roles that must use MFA (Settings.mfa_roles) reach only these paths until they have set it up.
MFA_SETUP_PATHS = frozenset({"/api/v1/me", "/api/v1/auth/mfa", "/api/v1/auth/mfa/setup",
                             "/api/v1/auth/mfa/confirm", "/api/v1/auth/logout"})


def get_current_user(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise UnauthenticatedError("missing bearer token")
    user_id, token_version = decode_access_token(credentials.credentials, settings=settings)
    # The user row, not the token, is the authority: deactivation, role changes and revocation
    # (a bumped token_version) apply immediately instead of when the token expires.
    user = session.get(User, user_id)
    if user is None or not user.is_active or user.token_version != token_version:
        raise UnauthenticatedError("user is unknown or inactive, or the token was revoked")
    if user.role == Role.GUEST:
        # A visitor of the public demo: only while it runs, and only on the listed routes.
        if not settings.demo_mode:
            raise UnauthenticatedError("the public demo is closed")
        local = str(getattr(request.scope.get("route"), "path_format", ""))
        check_guest_route(request.method, route_template(request.scope["path"], local))
        return user
    # One gate at a time: a temporary password is replaced first, then MFA is set up. (Applying
    # both at once deadlocked new approver accounts: each gate refused the other's route.)
    if user.must_change_password:
        if request.url.path not in PASSWORD_CHANGE_PATHS:
            raise PasswordChangeRequiredError(
                "choose a new password first (POST /auth/change-password)")
    elif (user.mfa_enabled_at is None and user.role.value in settings.mfa_roles
            and request.url.path not in MFA_SETUP_PATHS):
        raise MfaSetupRequiredError(
            "your role must use two-step sign-in: set it up first (POST /auth/mfa/setup)")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permission(permission: Permission) -> Callable[[User], User]:
    def _check(user: CurrentUser) -> User:
        if not has_permission(user.role, permission):
            raise ForbiddenError(f"role '{user.role.value}' lacks permission '{permission.value}'")
        return user

    return _check
