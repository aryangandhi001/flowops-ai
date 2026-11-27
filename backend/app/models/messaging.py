"""Outgoing email and password-reset tokens (Phase 12, gap P5).

``notifications`` is an outbox for email: the worker's planner inserts one row per message with a
unique ``dedupe_key`` (so each email is created exactly once however often the planner runs), and
the sender delivers pending rows with retries. ``password_reset_tokens`` stores only the SHA-256 of
each emailed token, never the token itself.
"""

import datetime as dt

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, text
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
