"""Deliver pending emails (a worker step, right after the planner).

Standard library only: ``smtplib`` and ``email.message.EmailMessage``. One SMTP connection per
batch, a timeout on every network call, and retries after 1 min, 5 min, 30 min and 2 h; a fifth
failure marks the email ``dead`` (the System page lists dead emails). Rows are claimed with
``FOR UPDATE SKIP LOCKED`` so two workers never send the same email.

Without ``FLOWOPS_SMTP_HOST`` the ``LogTransport`` writes each email to the log instead (development
and tests); production starts anyway and the System page says email is not configured.
"""

import contextlib
import datetime as dt
import smtplib
import ssl
from collections.abc import Sequence
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Notification
from app.models.enums import NotificationStatus
from app.notifications.outbox import SECRET_KINDS
from app.observability.logging import get_logger

log = get_logger("notifications")
RETRY_AFTER = (dt.timedelta(minutes=1), dt.timedelta(minutes=5), dt.timedelta(minutes=30),
               dt.timedelta(hours=2))
MAX_ATTEMPTS = len(RETRY_AFTER) + 1


class Transport(Protocol):
    def send(self, messages: Sequence[EmailMessage]) -> list[str | None]:
        """Send each message; return None for a success or the error text, per message."""
        ...


class LogTransport:
    """No SMTP configured: log the email (subject and recipient only, never the body)."""

    def send(self, messages: Sequence[EmailMessage]) -> list[str | None]:
        for m in messages:
            log.info("email_not_sent_no_smtp", to=m["To"], subject=m["Subject"])
        return [None for _ in messages]


class SmtpTransport:
    def __init__(self, settings: Settings) -> None:
        self.s = settings

    def _connect(self) -> smtplib.SMTP:
        s = self.s
        context = ssl.create_default_context()
        if s.smtp_security == "ssl":
            client: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port,
                                                    timeout=s.smtp_timeout_seconds,
                                                    context=context)
        else:
            client = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds)
            if s.smtp_security == "starttls":
                client.starttls(context=context)
        if s.smtp_username:
            client.login(s.smtp_username, s.smtp_password.get_secret_value())
        return client

    def send(self, messages: Sequence[EmailMessage]) -> list[str | None]:
        try:
            client = self._connect()
        except (OSError, smtplib.SMTPException) as exc:
            return [_short(exc) for _ in messages]
        results: list[str | None] = []
        try:
            for m in messages:
                try:
                    client.send_message(m)
                    results.append(None)
                except smtplib.SMTPRecipientsRefused as exc:
                    results.append(_short(exc))
                except (OSError, smtplib.SMTPException) as exc:
                    results.append(_short(exc))
                    results.extend(_short(exc) for _ in messages[len(results):])
                    break
        finally:
            with contextlib.suppress(OSError, smtplib.SMTPException):
                client.quit()
        return results


def _short(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:500]


def transport_for(settings: Settings) -> Transport:
    return SmtpTransport(settings) if settings.email_enabled else LogTransport()


def to_message(n: Notification, settings: Settings) -> EmailMessage:
    m = EmailMessage()
    m["From"] = settings.smtp_from or formataddr(("FlowOps", "flowops@localhost"))
    m["To"] = n.recipient_email
    m["Subject"] = n.subject
    m["Message-ID"] = make_msgid(domain=(settings.smtp_from.rpartition("@")[2].rstrip(">")
                                         or "flowops.local"))
    m["Auto-Submitted"] = "auto-generated"          # RFC 3834: no auto-replies to this
    m.set_content(n.body_text)
    m.add_alternative(n.body_html, subtype="html")
    return m


@dataclass(frozen=True)
class SendReport:
    sent: int
    failed: int
    dead: int


def send_due(session: Session, transport: Transport, *, now: dt.datetime, settings: Settings,
             batch: int = 20) -> SendReport:
    """Send up to ``batch`` due emails and commit their new state."""
    rows = list(session.scalars(
        select(Notification)
        .where(Notification.status.in_([NotificationStatus.PENDING, NotificationStatus.FAILED]),
               Notification.next_attempt_at <= now)
        .order_by(Notification.next_attempt_at, Notification.id)
        .limit(batch).with_for_update(skip_locked=True)))
    if not rows:
        session.rollback()
        return SendReport(0, 0, 0)
    results = transport.send([to_message(n, settings) for n in rows])
    sent = failed = dead = 0
    for n, error in zip(rows, results, strict=True):
        n.attempts += 1
        settled = error is None or n.attempts >= MAX_ATTEMPTS
        if error is None:
            n.status, n.sent_at, n.last_error = NotificationStatus.SENT, now, None
            sent += 1
        elif n.attempts >= MAX_ATTEMPTS:
            n.status, n.last_error = NotificationStatus.DEAD, error
            dead += 1
            log.warning("email_dead", notification_id=n.id, kind=n.kind, error=error)
        else:
            n.status, n.last_error = NotificationStatus.FAILED, error
            n.next_attempt_at = now + RETRY_AFTER[n.attempts - 1]
            failed += 1
        if settled and n.kind in SECRET_KINDS:
            n.body_text = n.body_html = "[removed after sending: it contained a one-time link]"
    session.commit()
    return SendReport(sent, failed, dead)
