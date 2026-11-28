"""Authentication and identity (docs/architecture/04-api-contracts.md §1).

* ``POST /auth/login``: email + password -> access token. Production sign-in.
* ``POST /auth/change-password``: the signed-in user picks a new password (required after an
  admin creates the account or resets it); every older token of theirs stops working.
* ``POST /auth/logout``: revokes every token of the user (all devices).
* ``GET /auth/config``: tells the sign-in page which methods exist.
* ``POST /auth/dev-token``: development only. Issues a token for a seeded user **without a
  password**, so the dashboard and tests can act as different roles. Returns 404 when
  ``FLOWOPS_ENV=prod``, as if it did not exist.

Token lifetimes are security time: tokens are always signed with the real clock, even when the
business clock is frozen (``FLOWOPS_FROZEN_NOW``), because the JWT library checks expiry against
real time. Lockout uses the real clock for the same reason.
"""

import datetime as dt
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from sqlalchemy import select

from app import __version__
from app.api.deps import ClockDep, CurrentUser, SessionDep, SettingsDep, UnitSessionDep
from app.core.clock import BUSINESS_TIMEZONE, SystemClock
from app.core.config import Settings
from app.core.errors import NotFoundError, UnauthenticatedError, ValidationFailedError
from app.core.security import ROLE_PERMISSIONS, create_access_token
from app.models import User
from app.schemas.auth import (
    AuthConfig,
    ChangePasswordRequest,
    DevTokenRequest,
    LoginRequest,
    MessageResponse,
    PasswordResetConfirm,
    PasswordResetRequest,
    TokenResponse,
    UserRead,
)
from app.services.identity import accounts, password_reset

router = APIRouter(tags=["auth"])


def user_read(user: User) -> UserRead:
    return UserRead(id=user.id, email=user.email, display_name=user.display_name, role=user.role,
                    permissions=sorted(p.value for p in ROLE_PERMISSIONS[user.role]),
                    must_change_password=user.must_change_password)


def _token_response(user: User, settings: Settings) -> TokenResponse:
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=settings, clock=SystemClock(),
                                token_version=user.token_version)
    return TokenResponse(access_token=token, expires_in=settings.jwt_ttl_minutes * 60,
                         user=user_read(user))


def _policy(settings: Settings) -> accounts.LoginPolicy:
    return accounts.LoginPolicy(max_failures=settings.login_max_failures,
                                lockout=dt.timedelta(minutes=settings.login_lockout_minutes))


@router.get("/auth/config", response_model=AuthConfig)
def auth_config(settings: SettingsDep, clock: ClockDep) -> AuthConfig:
    return AuthConfig(password_login=True, dev_login=settings.env != "prod", version=__version__,
                      payout_mode=settings.payout_mode,
                      business_date=clock.now().astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date(),
                      password_reset=settings.email_enabled)


@router.post("/auth/login", response_model=TokenResponse)
def login(body: LoginRequest, session: UnitSessionDep, settings: SettingsDep) -> TokenResponse:
    try:
        user = accounts.authenticate(session, email=body.email, password=body.password,
                                     clock=SystemClock(), policy=_policy(settings))
    except UnauthenticatedError:
        session.commit()        # keep the failure count and its audit row; then answer 401
        raise
    response = _token_response(user, settings)
    session.commit()
    return response


RESET_SENT = ("If an active account uses that email, a link to choose a new password is on its "
              "way. It works once, for 30 minutes.")


@router.post("/auth/password-reset/request", response_model=MessageResponse, status_code=202)
def request_password_reset(body: PasswordResetRequest, request: Request,
                           session: UnitSessionDep, settings: SettingsDep) -> MessageResponse:
    """Always the same answer, so it never tells whether an account exists. Limited per IP like
    sign-in (``api/ratelimit.py``) and per account (three an hour) in the service."""
    password_reset.request_reset(session, email=body.email, settings=settings,
                                 ip=request.client.host if request.client else None,
                                 clock=SystemClock())
    session.commit()
    return MessageResponse(detail=RESET_SENT)


@router.post("/auth/password-reset/confirm", response_model=MessageResponse)
def confirm_password_reset(body: PasswordResetConfirm, session: UnitSessionDep) -> MessageResponse:
    try:
        password_reset.confirm_reset(session, token=body.token, new_password=body.new_password,
                                     clock=SystemClock())
    except ValidationFailedError:
        session.commit()        # an invalid or expired link is audited
        raise
    session.commit()
    return MessageResponse(detail="Password changed. Sign in with the new password; other "
                                  "devices were signed out.")


@router.post("/auth/change-password", response_model=TokenResponse)
def change_password(body: ChangePasswordRequest, user: CurrentUser, session: UnitSessionDep,
                    settings: SettingsDep) -> TokenResponse:
    # ``user`` was loaded by the authentication dependency's session; change the row through
    # this request's own unit session, which commits.
    me_ = session.get_one(User, user.id)
    try:
        accounts.change_password(session, me_, current_password=body.current_password,
                                 new_password=body.new_password, clock=SystemClock())
    except ValidationFailedError:
        session.commit()        # a wrong current password is audited
        raise
    response = _token_response(me_, settings)    # a fresh token for the new token_version
    session.commit()
    return response


@router.post("/auth/logout", status_code=204)
def logout(user: CurrentUser, session: SessionDep) -> None:
    accounts.sign_out_everywhere(session, user, clock=SystemClock())


@router.post("/auth/dev-token", response_model=TokenResponse)
def issue_dev_token(body: DevTokenRequest, session: SessionDep, settings: SettingsDep
                    ) -> TokenResponse:
    if settings.env == "prod":
        raise NotFoundError("not found")
    user = session.scalars(select(User).where(User.email == body.email.lower())).one_or_none()
    if user is None or not user.is_active:
        raise NotFoundError("no active user with that email")
    return _token_response(user, settings)


@router.get("/me", response_model=UserRead)
def me(user: CurrentUser) -> UserRead:
    return user_read(user)
