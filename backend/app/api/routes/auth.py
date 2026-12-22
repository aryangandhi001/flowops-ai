"""Authentication and identity (docs/architecture/04-api-contracts.md §1).

* ``POST /auth/login``: email + password -> access token. Production sign-in.
* ``POST /auth/change-password``: the signed-in user picks a new password (required after an
  admin creates the account or resets it); every older token of theirs stops working.
* ``POST /auth/logout``: revokes every token of the user (all devices).
* Two-step sign-in (Phase 13): when the account uses MFA, ``/auth/login`` answers with a short
  ticket instead of a token, and ``POST /auth/mfa/verify`` exchanges the ticket and a code (or a
  recovery code) for the token. ``/auth/mfa/setup`` and ``/auth/mfa/confirm`` turn it on;
  ``/auth/mfa/recovery-codes`` replaces the codes; ``/auth/mfa/disable`` turns it off where the
  role allows. See ``app/services/identity/mfa.py``.
* ``GET /auth/config``: tells the sign-in page which methods exist.
* ``POST /auth/guest``: public demo only (``FLOWOPS_DEMO_MODE``, ``app/demo``). A new throw-away
  guest account and its token, valid until the next scheduled reset deletes the account. Returns
  404 when demo mode is off, as if it did not exist.
* ``POST /auth/dev-token``: development only. Issues a token for a seeded user **without a
  password**, so the dashboard and tests can act as different roles. Returns 404 when
  ``FLOWOPS_ENV=prod``, as if it did not exist.

Token lifetimes are security time: tokens are always signed with the real clock, even when the
business clock is frozen (``FLOWOPS_FROZEN_NOW``), because the JWT library checks expiry against
real time. Lockout uses the real clock for the same reason.
"""

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app import __version__
from app.api.deps import ClockDep, CurrentUser, SessionDep, SettingsDep, UnitSessionDep
from app.api.ratelimit import RateLimiter, limit_reached
from app.core.clock import BUSINESS_TIMEZONE, SystemClock
from app.core.config import Settings
from app.core.errors import NotFoundError, UnauthenticatedError, ValidationFailedError
from app.core.security import (
    MFA_TICKET_TTL,
    ROLE_PERMISSIONS,
    create_access_token,
    create_mfa_ticket,
    decode_mfa_ticket,
)
from app.demo import guests
from app.demo.schedule import next_boundary
from app.models import User
from app.schemas.auth import (
    AuthConfig,
    ChangePasswordRequest,
    DemoInfo,
    DevTokenRequest,
    LoginRequest,
    MessageResponse,
    MfaChallenge,
    MfaCodeRequest,
    MfaEnabledResponse,
    MfaSetup,
    MfaStatus,
    MfaVerifyRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    RecoveryCodes,
    TokenResponse,
    UserRead,
)
from app.services.identity import accounts, mfa, password_reset

router = APIRouter(tags=["auth"])


def user_read(user: User, settings: Settings) -> UserRead:
    return UserRead(id=user.id, email=user.email, display_name=user.display_name, role=user.role,
                    permissions=sorted(p.value for p in ROLE_PERMISSIONS[user.role]),
                    must_change_password=user.must_change_password,
                    mfa_enabled=mfa.is_enabled(user), mfa_required=mfa.is_required(user, settings))


def _token_response(user: User, settings: Settings) -> TokenResponse:
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=settings, clock=SystemClock(),
                                token_version=user.token_version)
    return TokenResponse(access_token=token, expires_in=settings.jwt_ttl_minutes * 60,
                         user=user_read(user, settings))


def _policy(settings: Settings) -> accounts.LoginPolicy:
    return accounts.LoginPolicy(max_failures=settings.login_max_failures,
                                lockout=dt.timedelta(minutes=settings.login_lockout_minutes))


@router.get("/auth/config", response_model=AuthConfig)
def auth_config(settings: SettingsDep, clock: ClockDep) -> AuthConfig:
    demo = (DemoInfo(resets_at=next_boundary(SystemClock().now(), settings.demo_reset_hours),
                     reset_hours=settings.demo_reset_hours) if settings.demo_mode else None)
    return AuthConfig(password_login=True, dev_login=settings.env != "prod", version=__version__,
                      payout_mode=settings.payout_mode,
                      business_date=clock.now().astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date(),
                      password_reset=settings.email_enabled, demo=demo)


@router.post("/auth/guest", response_model=TokenResponse, status_code=201,
             responses={429: {"description": "The demo is full for this hour; see Retry-After"}})
def enter_demo(request: Request, session: UnitSessionDep, settings: SettingsDep) -> Any:
    """Public demo only: one throw-away guest account per visitor (``app/demo/guests.py``).
    Limited per IP with sign-in's budget, and for everyone together per hour."""
    if not settings.demo_mode:
        raise NotFoundError("not found")
    limiter: RateLimiter = request.app.state.rate_limiter      # always present in demo mode
    everyone = limiter.check("guests_all", limiter.limits["guests_all"])
    if not everyone.allowed:
        return limit_reached(everyone, "the demo has had many visitors this hour; please try "
                                       "again later")
    clock = SystemClock()                    # security time, like every token (module docstring)
    user = guests.enter(session, clock=clock)
    ttl = guests.session_ttl(settings, clock.now())
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=settings, clock=clock, token_version=user.token_version,
                                ttl=ttl)
    session.commit()
    expires_in = int(min(ttl.total_seconds(), settings.jwt_ttl_minutes * 60))
    body = TokenResponse(access_token=token, expires_in=expires_in, user=user_read(user, settings))
    return JSONResponse(body.model_dump(mode="json"), status_code=201)


@router.post("/auth/login", response_model=TokenResponse | MfaChallenge)
def login(body: LoginRequest, session: UnitSessionDep,
          settings: SettingsDep) -> TokenResponse | MfaChallenge:
    try:
        user = accounts.authenticate(session, email=body.email, password=body.password,
                                     clock=SystemClock(), policy=_policy(settings))
    except UnauthenticatedError:
        session.commit()        # keep the failure count and its audit row; then answer 401
        raise
    if mfa.is_enabled(user):
        ticket = create_mfa_ticket(user_id=user.id, token_version=user.token_version,
                                   settings=settings, clock=SystemClock())
        session.commit()
        return MfaChallenge(ticket=ticket, expires_in=int(MFA_TICKET_TTL.total_seconds()))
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


@router.post("/auth/mfa/verify", response_model=TokenResponse)
def verify_mfa(body: MfaVerifyRequest, session: UnitSessionDep,
               settings: SettingsDep) -> TokenResponse:
    """Second sign-in step: the ticket from ``/auth/login`` and a code from the authenticator
    app (or one recovery code). Public; limited per IP with sign-in's budget."""
    user_id, token_version = decode_mfa_ticket(body.ticket, settings=settings)
    user = session.get(User, user_id, with_for_update=True)
    if user is None or user.token_version != token_version:
        raise UnauthenticatedError("this sign-in step expired; sign in again")
    try:
        mfa.verify_sign_in(session, user, code=body.code, recovery_code=body.recovery_code,
                           settings=settings, clock=SystemClock(), policy=_policy(settings))
    except UnauthenticatedError:
        session.commit()        # the failure count, a lockout and the audit row stay
        raise
    response = _token_response(user, settings)
    session.commit()
    return response


@router.get("/auth/mfa", response_model=MfaStatus)
def mfa_status(user: CurrentUser, session: SessionDep, settings: SettingsDep) -> MfaStatus:
    return MfaStatus(enabled=mfa.is_enabled(user), required=mfa.is_required(user, settings),
                     enabled_at=user.mfa_enabled_at,
                     recovery_codes_left=mfa.remaining_recovery_codes(session, user))


@router.post("/auth/mfa/setup", response_model=MfaSetup)
def mfa_setup(user: CurrentUser, session: UnitSessionDep, settings: SettingsDep) -> MfaSetup:
    me_ = session.get_one(User, user.id)
    enrolment = mfa.begin_enrolment(session, me_, settings=settings, clock=SystemClock())
    session.commit()
    return MfaSetup(secret=enrolment.secret, otpauth_uri=enrolment.otpauth_uri)


@router.post("/auth/mfa/confirm", response_model=MfaEnabledResponse)
def mfa_confirm(body: MfaCodeRequest, user: CurrentUser, session: UnitSessionDep,
                settings: SettingsDep) -> MfaEnabledResponse:
    me_ = session.get_one(User, user.id)
    try:
        codes = mfa.confirm_enrolment(session, me_, code=body.code, settings=settings,
                                      clock=SystemClock())
    except ValidationFailedError:
        session.commit()        # the failed attempt is audited
        raise
    token = _token_response(me_, settings)    # older sessions were signed out
    session.commit()
    return MfaEnabledResponse(**token.model_dump(), recovery_codes=codes)


@router.post("/auth/mfa/recovery-codes", response_model=RecoveryCodes)
def mfa_recovery_codes(body: MfaCodeRequest, user: CurrentUser, session: UnitSessionDep,
                       settings: SettingsDep) -> RecoveryCodes:
    me_ = session.get_one(User, user.id)
    try:
        codes = mfa.regenerate_recovery_codes(session, me_, code=body.code, settings=settings,
                                              clock=SystemClock())
    except ValidationFailedError:
        session.commit()
        raise
    session.commit()
    return RecoveryCodes(recovery_codes=codes)


@router.post("/auth/mfa/disable", response_model=TokenResponse)
def mfa_disable(body: MfaCodeRequest, user: CurrentUser, session: UnitSessionDep,
                settings: SettingsDep) -> TokenResponse:
    me_ = session.get_one(User, user.id)
    try:
        mfa.disable(session, me_, code=body.code, settings=settings, clock=SystemClock())
    except ValidationFailedError:
        session.commit()
        raise
    response = _token_response(me_, settings)    # older sessions were signed out
    session.commit()
    return response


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
def me(user: CurrentUser, settings: SettingsDep) -> UserRead:
    return user_read(user, settings)
