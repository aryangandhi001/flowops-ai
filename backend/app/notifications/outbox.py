"""Insert an email into the ``notifications`` outbox, at most once per ``dedupe_key``. The worker's
sender delivers it. Kept free of business imports so services (password reset) can use it."""

import datetime as dt

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Notification, User
from app.models.enums import NotificationStatus
from app.notifications.content import Email

# Emails whose body holds a secret (a password-reset link): the sender blanks the stored body as
# soon as the email is sent or given up, so the database never keeps a usable link.
SECRET_KINDS = frozenset({"password_reset"})


def enqueue(session: Session, *, kind: str, key: str, user: User | None, email: str,
            content: Email, now: dt.datetime) -> bool:
    """Insert one email unless one with ``key`` exists. Returns whether it was new."""
    new_id = session.scalar(insert(Notification).values(
        kind=kind, dedupe_key=key[:200], recipient_user_id=user.id if user else None,
        recipient_email=email, subject=content.subject, body_text=content.text,
        body_html=content.html, status=NotificationStatus.PENDING, next_attempt_at=now,
    ).on_conflict_do_nothing(index_elements=["dedupe_key"]).returning(Notification.id))
    return new_id is not None
