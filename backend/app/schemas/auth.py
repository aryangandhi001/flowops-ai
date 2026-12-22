"""Request/response schemas for authentication, identity and admin user management."""

import datetime as dt
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import Role

Email = Annotated[str, Field(min_length=3, max_length=254)]
# The policy (length, common passwords, own name) is checked in app/core/passwords.py, so the
# client gets every reason at once; here only the hard bounds that protect the hash function.
Password = Annotated[str, Field(min_length=1, max_length=128)]
DisplayName = Annotated[str, Field(min_length=1, max_length=120)]


class DevTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email
    password: Password


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: Password
    new_password: Password


class PasswordResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email


class PasswordResetConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Annotated[str, Field(min_length=20, max_length=200)]
    new_password: Password


class MessageResponse(BaseModel):
    detail: str


class DemoInfo(BaseModel):
    """The public demo's schedule: anyone may enter as a guest (``POST /auth/guest``), and
    everything visitors did is deleted at ``resets_at``."""

    resets_at: dt.datetime
    reset_hours: int


class AuthConfig(BaseModel):
    """What the sign-in page should offer. ``dev_login`` is false in production."""

    password_login: bool
    dev_login: bool
    version: str
    payout_mode: str = "simulated"   # "manual" in production: finance records bank payouts
    business_date: dt.date | None = None   # today on the server's business clock (IST)
    password_reset: bool = False           # "Forgot your password?" by email (SMTP configured)
    demo: DemoInfo | None = None           # set only on a public demo (FLOWOPS_DEMO_MODE)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    display_name: str
    role: Role
    permissions: list[str]
    must_change_password: bool = False
    mfa_enabled: bool = False      # two-step sign-in is on
    mfa_required: bool = False     # the role must use it (the dashboard shows the set-up first)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="seconds until the access token expires")
    user: UserRead


class MfaChallenge(BaseModel):
    """The password was right; the account uses two-step sign-in, so send a code with this
    ticket to ``POST /auth/mfa/verify``."""
    mfa_required: bool = True
    ticket: str
    expires_in: int = Field(description="seconds the ticket stays valid")


MfaCode = Annotated[str, Field(min_length=6, max_length=10)]
RecoveryCode = Annotated[str, Field(min_length=16, max_length=32)]


class MfaVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: Annotated[str, Field(min_length=20, max_length=2000)]
    code: MfaCode | None = None
    recovery_code: RecoveryCode | None = None


class MfaSetup(BaseModel):
    secret: str = Field(description="base32 secret, for typing into the app by hand")
    otpauth_uri: str = Field(description="otpauth:// URI, shown as a QR code")


class MfaCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: MfaCode


class RecoveryCodes(BaseModel):
    recovery_codes: list[str] = Field(description="one-time codes; shown only this once")


class MfaEnabledResponse(TokenResponse):
    """MFA is on: every older session was signed out, so this carries a fresh token."""
    recovery_codes: list[str] = Field(description="one-time codes; shown only this once")


class MfaStatus(BaseModel):
    enabled: bool
    required: bool
    enabled_at: dt.datetime | None
    recovery_codes_left: int


class AdminUserRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    display_name: str
    role: Role
    is_active: bool
    has_password: bool
    must_change_password: bool
    locked_until: dt.datetime | None
    last_login_at: dt.datetime | None
    password_changed_at: dt.datetime | None
    created_at: dt.datetime
    mfa_enabled: bool = False
    mfa_required: bool = False


class CreateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email
    display_name: DisplayName
    role: Role
    temporary_password: Password


class UpdateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: DisplayName | None = None
    role: Role | None = None
    is_active: bool | None = None


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    temporary_password: Password
