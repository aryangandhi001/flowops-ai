"""Users: human actors and the single ``system`` principal used by event handlers.

Password fields (migration 0003) are described in ``app/core/passwords.py`` and
``app/api/routes/auth.py``. ``password_hash`` is NULL for accounts that cannot sign in with a
password: seeded demo users (development sign-in only) and the ``system`` principal.
"""

import datetime as dt

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String, Text, false, text, true
from sqlalchemy.orm import Mapped, mapped_column

from app.core.security import Role
from app.database.base import Base, IdPk, Timestamps, enum_column


class User(IdPk, Timestamps, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(120))
    role: Mapped[Role] = enum_column(Role, "role")
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    password_hash: Mapped[str | None] = mapped_column(Text)
    failed_logins: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    locked_until: Mapped[dt.datetime | None]
    token_version: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    must_change_password: Mapped[bool] = mapped_column(default=False, server_default=false())
    password_changed_at: Mapped[dt.datetime | None]
    last_login_at: Mapped[dt.datetime | None]
    # Two-step sign-in (Phase 13, migration 0008). The TOTP secret is derived from FLOWOPS_MFA_KEY
    # and this nonce (services/identity/mfa.py); a nonce without mfa_enabled_at is an unconfirmed
    # enrolment. mfa_last_step refuses a code whose 30 s step was already used (replay).
    mfa_nonce: Mapped[str | None] = mapped_column(String(64))
    mfa_enabled_at: Mapped[dt.datetime | None]
    mfa_last_step: Mapped[int | None] = mapped_column(BigInteger)

    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("failed_logins >= 0", name="failed_logins_nonnegative"),
        CheckConstraint("token_version >= 0", name="token_version_nonnegative"),
        CheckConstraint("role <> 'system' OR password_hash IS NULL",
                        name="system_has_no_password"),
        CheckConstraint("role <> 'guest' OR password_hash IS NULL",
                        name="guest_has_no_password"),
        CheckConstraint("mfa_enabled_at IS NULL OR mfa_nonce IS NOT NULL",
                        name="mfa_enabled_has_nonce"),
    )


class MfaRecoveryCode(IdPk, Base):
    """One-time recovery codes for two-step sign-in (0008). Only the SHA-256 of each code is
    stored; ``used_at`` marks a used code, ``revoked_at`` one replaced by a new set."""

    __tablename__ = "mfa_recovery_codes"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    used_at: Mapped[dt.datetime | None]
    revoked_at: Mapped[dt.datetime | None]


class RateLimitBucket(Base):
    """Fixed-window request counter for one client key (``app/api/ratelimit.py``, 0004)."""

    __tablename__ = "rate_limit_buckets"

    key: Mapped[str] = mapped_column(String(160), primary_key=True)
    window_start: Mapped[dt.datetime]
    count: Mapped[int]

    __table_args__ = (CheckConstraint("count >= 1", name="count_positive"),)
