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


class AuthConfig(BaseModel):
    """What the sign-in page should offer. ``dev_login`` is false in production."""

    password_login: bool
    dev_login: bool
    version: str
    payout_mode: str = "simulated"   # "manual" in production: finance records bank payouts
    business_date: dt.date | None = None   # today on the server's business clock (IST)
    password_reset: bool = False           # "Forgot your password?" by email (SMTP configured)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    display_name: str
    role: Role
    permissions: list[str]
    must_change_password: bool = False


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="seconds until the access token expires")
    user: UserRead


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
