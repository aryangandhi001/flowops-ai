"""Users: human actors and the single ``system`` principal used by event handlers.

Password fields (migration 0003) are described in ``app/core/passwords.py`` and
``app/api/routes/auth.py``. ``password_hash`` is NULL for accounts that cannot sign in with a
password: seeded demo users (development sign-in only) and the ``system`` principal.
"""

import datetime as dt

from sqlalchemy import CheckConstraint, String, Text, false, text, true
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

    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("failed_logins >= 0", name="failed_logins_nonnegative"),
        CheckConstraint("token_version >= 0", name="token_version_nonnegative"),
        CheckConstraint("role <> 'system' OR password_hash IS NULL",
                        name="system_has_no_password"),
    )


class RateLimitBucket(Base):
    """Fixed-window request counter for one client key (``app/api/ratelimit.py``, 0004)."""

    __tablename__ = "rate_limit_buckets"

    key: Mapped[str] = mapped_column(String(160), primary_key=True)
    window_start: Mapped[dt.datetime]
    count: Mapped[int]

    __table_args__ = (CheckConstraint("count >= 1", name="count_positive"),)
