"""Email notifications (Phase 12, gap P5): the planner creates each email exactly once for the right
people, and the sender delivers with retries. A fake transport stands in for SMTP."""

import datetime as dt
from collections.abc import Sequence
from decimal import Decimal
from email.message import EmailMessage

import factories as f
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import Role
from app.models import ApprovalRequest, Escalation, Notification, User
from app.models.enums import ApprovalActionType, EscalationReason, NotificationStatus
from app.notifications.content import rupees
from app.notifications.planner import plan_notifications
from app.notifications.sender import MAX_ATTEMPTS, send_due

NOW = dt.datetime.now(dt.UTC)        # created_at defaults to the database's now()


class FakeTransport:
    def __init__(self, fail: str | None = None) -> None:
        self.sent: list[EmailMessage] = []
        self.fail = fail

    def send(self, messages: Sequence[EmailMessage]) -> list[str | None]:
        if self.fail:
            return [self.fail for _ in messages]
        self.sent.extend(messages)
        return [None for _ in messages]


@pytest.fixture
def mail_settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"public_url": "https://flowops.example.in",
                                       "smtp_from": "FlowOps <flowops@example.in>",
                                       "payout_mode": "manual"})


def _user(db: Session, who: str) -> User:
    return db.scalars(select(User).where(User.email == f"{who}@flowops.local")).one()


def _emails(db: Session, kind: str) -> list[Notification]:
    return list(db.scalars(select(Notification).where(Notification.kind == kind)
                           .order_by(Notification.id)))


def _approval(db: Session, requester: User, **o: object) -> ApprovalRequest:
    refund = f.make_refund(db, amount=Decimal("14160.00"))
    db.flush()
    return f.make_approval(db, **{
        "action_type": ApprovalActionType.REFUND_PROCESS, "entity_type": "refund_request",
        "entity_id": refund.id, "amount": Decimal("14160.00"),
        "required_role": Role.FINANCE_MANAGER,
        "requested_by_user_id": requester.id, "reason": "cumulative refunds exceed the limit",
        "expires_at": NOW + dt.timedelta(days=2)} | o)


def test_rupees_use_indian_grouping() -> None:
    assert rupees(Decimal("141600")) == "₹1,41,600.00"
    assert rupees("12345678.5") == "₹1,23,45,678.50"
    assert rupees(Decimal("999")) == "₹999.00"


def test_an_approval_request_emails_each_decider_once(db: Session,
                                                      mail_settings: Settings) -> None:
    requester = f.make_user(db, role=Role.FINANCE_MANAGER)   # a manager asking: not emailed
    _approval(db, requester)
    db.flush()
    first = plan_notifications(db, now=NOW, settings=mail_settings)
    db.commit()
    again = plan_notifications(db, now=NOW, settings=mail_settings)
    emails = _emails(db, "approval_requested")
    assert first >= 1 and again == 0
    recipients = {e.recipient_email for e in emails}
    assert requester.email not in recipients
    managers = set(db.scalars(select(User.email).where(User.role == Role.FINANCE_MANAGER,
                                                        User.is_active.is_(True))))
    assert recipients == managers - {requester.email}
    body = emails[0].body_text
    assert "₹14,160.00" in body and "https://flowops.example.in/approvals" in body
    assert emails[0].subject.startswith("Approval needed: Refund RF-")


def test_inactive_people_and_stale_items_get_nothing(db: Session,
                                                     mail_settings: Settings) -> None:
    for u in db.scalars(select(User).where(User.role == Role.FINANCE_MANAGER)):
        if u.email != "finance.manager1@flowops.local":
            u.is_active = False
    a = _approval(db, _user(db, "support.agent1"))
    db.flush()
    plan_notifications(db, now=NOW + dt.timedelta(hours=25), settings=mail_settings)
    assert _emails(db, "approval_requested") == []           # older than 24 h: never sent
    plan_notifications(db, now=NOW, settings=mail_settings)
    assert {e.recipient_email for e in _emails(db, "approval_requested")} == {
        "finance.manager1@flowops.local"}
    assert a.status == "pending"


def test_the_requester_hears_the_decision(db: Session, mail_settings: Settings) -> None:
    agent, manager = _user(db, "support.agent1"), _user(db, "finance.manager1")
    _approval(db, agent, status="rejected", decided_by_user_id=manager.id, decided_at=NOW,
              decision_note="Photos do not show damage.")
    db.flush()
    plan_notifications(db, now=NOW, settings=mail_settings)
    (email,) = _emails(db, "approval_decided")
    assert email.recipient_email == agent.email and email.subject.startswith("Rejected: Refund")
    assert "Photos do not show damage." in email.body_text


def test_an_escalation_emails_its_queue_without_contact_details(db: Session,
                                                                mail_settings: Settings) -> None:
    db.add(Escalation(entity_type="support_ticket", entity_id="TCK-9001",
                      reason_code=EscalationReason.MISSING_INFORMATION,
                      assigned_role=Role.SUPPORT_AGENT,
                      details={"summary": "Customer meera@kaveri.example (+91 98450 11223) "
                                          "did not say which order."}))
    db.flush()
    plan_notifications(db, now=NOW, settings=mail_settings)
    emails = _emails(db, "escalation")
    agents = set(db.scalars(select(User.email).where(User.role == Role.SUPPORT_AGENT,
                                                      User.is_active.is_(True))))
    assert {e.recipient_email for e in emails} == agents
    assert "meera@" not in emails[0].body_text and "98450" not in emails[0].body_text
    assert "[contact removed]" in emails[0].body_text


def test_payouts_due_go_to_finance_in_manual_mode_only(db: Session, settings: Settings,
                                                       mail_settings: Settings) -> None:
    f.make_refund(db, status="processing")
    db.flush()
    plan_notifications(db, now=NOW, settings=settings)       # simulated mode: nothing
    assert _emails(db, "payout_due") == []
    plan_notifications(db, now=NOW, settings=mail_settings)
    roles = {db.get_one(User, e.recipient_user_id).role for e in _emails(db, "payout_due")}
    assert roles == {Role.FINANCE_ANALYST, Role.FINANCE_MANAGER}
    assert "record the bank reference" in _emails(db, "payout_due")[0].body_text


def test_sending_marks_emails_sent(db: Session, mail_settings: Settings) -> None:
    _approval(db, _user(db, "support.agent1"))
    db.flush()
    plan_notifications(db, now=NOW, settings=mail_settings)
    db.commit()                                   # as the worker does
    transport = FakeTransport()
    report = send_due(db, transport, now=NOW, settings=mail_settings)
    assert report.sent == len(transport.sent) >= 1
    message = transport.sent[0]
    assert message["From"] == "FlowOps <flowops@example.in>"
    assert message["Auto-Submitted"] == "auto-generated"
    html = message.get_body(("html",))
    assert html is not None
    assert '<a href="https://flowops.example.in/approvals"' in html.get_content()
    assert all(e.status == NotificationStatus.SENT and e.sent_at
               for e in _emails(db, "approval_requested"))


def test_failures_are_retried_then_dead(db: Session, mail_settings: Settings) -> None:
    _approval(db, _user(db, "support.agent1"))
    db.flush()
    plan_notifications(db, now=NOW, settings=mail_settings)
    db.commit()                                   # as the worker does
    down = FakeTransport(fail="SMTPServerDisconnected: gone")
    at = NOW
    waits = []
    for _ in range(MAX_ATTEMPTS - 1):
        send_due(db, down, now=at, settings=mail_settings)
        email = _emails(db, "approval_requested")[0]
        assert email.status == NotificationStatus.FAILED
        waits.append(email.next_attempt_at - at)
        assert send_due(db, down, now=at, settings=mail_settings).failed == 0   # not due yet
        at = email.next_attempt_at
    assert waits == [dt.timedelta(minutes=1), dt.timedelta(minutes=5),
                     dt.timedelta(minutes=30), dt.timedelta(hours=2)]
    report = send_due(db, down, now=at, settings=mail_settings)
    assert report.dead >= 1
    assert _emails(db, "approval_requested")[0].status == NotificationStatus.DEAD
    assert db.scalar(select(func.count()).select_from(Notification).where(
        Notification.status == NotificationStatus.DEAD)) == report.dead


def test_html_is_escaped(db: Session, mail_settings: Settings) -> None:
    db.add(Escalation(entity_type="support_ticket", entity_id="TCK-9002",
                      reason_code=EscalationReason.SUSPICIOUS_INPUT,
                      assigned_role=Role.SUPPORT_AGENT,
                      details={"summary": "<script>alert('x')</script>"}))
    db.flush()
    plan_notifications(db, now=NOW, settings=mail_settings)
    html = _emails(db, "escalation")[0].body_html
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_email_needs_a_sender_address(settings: Settings) -> None:
    with pytest.raises(ValueError, match="FLOWOPS_SMTP_FROM"):
        Settings.model_validate({**settings.model_dump(), "smtp_host": "smtp.example.in",
                                 "smtp_from": ""})
