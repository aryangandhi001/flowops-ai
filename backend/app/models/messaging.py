"""Outgoing email, password-reset tokens, heartbeats and alerts (Phase 12, gaps P5 and P7).

``notifications`` is an outbox for email: the worker's planner inserts one row per message with a
unique ``dedupe_key`` (so each email is created exactly once however often the planner runs), and
the sender delivers pending rows with retries. ``password_reset_tokens`` stores only the SHA-256 of
each emailed token, never the token itself.
"""

import datetime as dt
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, CreatedAt, IdPk, Timestamps, enum_column
from app.models.enums import NotificationStatus


class Notification(IdPk, Timestamps, Base):
    __tablename__ = "notifications"

    kind: Mapped[str] = mapped_column(String(40))     # approval_requested, payout_due, alert, ...
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)
    recipient_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    recipient_email: Mapped[str] = mapped_column(String(254))
    subject: Mapped[str] = mapped_column(String(200))
    body_text: Mapped[str] = mapped_column(Text)
    body_html: Mapped[str] = mapped_column(Text)
    status: Mapped[NotificationStatus] = enum_column(NotificationStatus, "status",
                                                     default=NotificationStatus.PENDING)
    attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    next_attempt_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    last_error: Mapped[str | None] = mapped_column(String(500))
    sent_at: Mapped[dt.datetime | None]

    __table_args__ = (
        CheckConstraint("attempts >= 0", name="attempts_nonnegative"),
        CheckConstraint("status <> 'sent' OR sent_at IS NOT NULL", name="sent_has_timestamp"),
        Index("ix_notifications_due", "next_attempt_at",
              postgresql_where=text("status IN ('pending', 'failed')")),
    )


class PasswordResetToken(IdPk, CreatedAt, Base):
    __tablename__ = "password_reset_tokens"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)   # sha256 hex of the token
    expires_at: Mapped[dt.datetime]
    used_at: Mapped[dt.datetime | None]
    requested_ip: Mapped[str | None] = mapped_column(String(64))


class SystemHeartbeat(Base):
    """The last time a background part reported in: ``worker`` (every 30 s) and ``backup``
    (written by deploy/backup.sh as the owner after each run, with the free space it saw)."""

    __tablename__ = "system_heartbeats"

    component: Mapped[str] = mapped_column(String(40), primary_key=True)
    last_ok_at: Mapped[dt.datetime | None]
    last_error_at: Mapped[dt.datetime | None]
    detail: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))


class SystemAlert(Base):
    """One row per health condition the worker watches; ``firing`` and when admins were told."""

    __tablename__ = "system_alerts"

    condition: Mapped[str] = mapped_column(String(60), primary_key=True)
    firing: Mapped[bool] = mapped_column(server_default=text("false"))
    since: Mapped[dt.datetime | None]
    last_notified_at: Mapped[dt.datetime | None]
    detail: Mapped[str | None] = mapped_column(String(500))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))


class DemoInstall(Base):
    """The marker of a public demo database (migration 0012). Present only if the database was
    marked while empty; the scheduled reset refuses to run without it. Written by the owner role
    only (``app/demo/reset.py``)."""

    __tablename__ = "demo_install"

    name: Mapped[str] = mapped_column(String(20), primary_key=True)      # always "demo": one row
    marked_at: Mapped[dt.datetime]
    last_reset_at: Mapped[dt.datetime]
    resets: Mapped[int] = mapped_column(Integer, server_default=text("0"))
