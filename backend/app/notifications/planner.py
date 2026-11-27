"""Decide which emails to send (a worker step, every ~15 s).

The planner reads the database; it never touches the ToolExecutor or the benchmarked workflows.
Approvals and escalations are created inside the executor, and adding domain events there would
change benchmarked code, so instead this step scans for new rows and inserts one ``notifications``
row per recipient with a unique ``dedupe_key``. However often it runs, each email exists once.

What it looks for (only items from the last 24 h that still need someone, so a first start or a
long outage never sends a flood of stale mail):

* approval requested: active people whose role may decide it, except the requester;
* approval decided: the requester, with the decider's note;
* new escalation: active people in the assigned role (``payout_overdue`` escalations go to finance
  managers this way);
* payout due (manual payout mode): finance analysts and managers.

Password-reset links (``identity``) and alerts (``health``) insert their own rows with
``enqueue``.
"""

import datetime as dt
import re
from collections.abc import Iterable
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.approvals.labels import approval_subject
from app.approvals.service import APPROVER_PERMISSION
from app.core.clock import BUSINESS_TIMEZONE
from app.core.config import Settings
from app.core.security import Role, has_permission
from app.models import (
    ApprovalRequest,
    Company,
    Customer,
    Escalation,
    Invoice,
    Notification,
    RefundPayout,
    RefundRequest,
    User,
)
from app.models.enums import (
    ApprovalStatus,
    EscalationStatus,
    NotificationStatus,
    RefundStatus,
)
from app.notifications.content import Email, build, link, rupees

LOOKBACK = dt.timedelta(hours=24)
IST = ZoneInfo(BUSINESS_TIMEZONE)
ACTION_WORDS = {"refund.process": "a refund", "quote.discount": "a quote discount",
                "credit_note.issue": "a credit note"}
# Escalation summaries can quote what a customer wrote; keep contact details out of email.
CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|\+?\d[\d\s-]{8,}\d")


def when(at: dt.datetime) -> str:
    """21 Oct 2026, 3:30 pm (IST), as the dashboard writes it."""
    local = at.astimezone(IST)
    return (f"{local.day} {local:%b %Y}, {local.hour % 12 or 12}:{local:%M} "
            f"{'am' if local.hour < 12 else 'pm'}")


def words(code: str) -> str:
    text = code.replace("_", " ").replace(".", " ")
    return text[:1].upper() + text[1:]


def enqueue(session: Session, *, kind: str, key: str, user: User | None, email: str,
            content: Email, now: dt.datetime) -> bool:
    """Insert one email unless one with ``key`` exists. Returns whether it was new."""
    new_id = session.scalar(insert(Notification).values(
        kind=kind, dedupe_key=key[:200], recipient_user_id=user.id if user else None,
        recipient_email=email, subject=content.subject, body_text=content.text,
        body_html=content.html, status=NotificationStatus.PENDING, next_attempt_at=now,
    ).on_conflict_do_nothing(index_elements=["dedupe_key"]).returning(Notification.id))
    return new_id is not None


def _people(session: Session) -> list[User]:
    return list(session.scalars(select(User).where(User.is_active.is_(True),
                                                    User.role != Role.SYSTEM)))


def _approvals_requested(session: Session, people: list[User], since: dt.datetime,
                         url: str) -> Iterable[tuple[str, str, User, Email]]:
    rows = session.scalars(select(ApprovalRequest).where(
        ApprovalRequest.status == ApprovalStatus.PENDING, ApprovalRequest.created_at >= since))
    for a in rows:
        permission = APPROVER_PERMISSION[a.action_type]
        subject = approval_subject(session, a) or words(a.action_type)
        requester = next((p.display_name for p in people if p.id == a.requested_by_user_id),
                         "A workflow")
        what = ACTION_WORDS.get(a.action_type, words(a.action_type).lower())
        for person in people:
            if person.id == a.requested_by_user_id or not has_permission(person.role, permission):
                continue
            yield "approval_requested", f"approval_requested:{a.id}:{person.id}", person, build(
                f"Approval needed: {subject}",
                [f"{requester} asks for your approval of {what}: {subject}"
                 + (f", {rupees(a.amount)}." if a.amount is not None else "."),
                 f"Why it needs approval: {a.reason}",
                 f"It expires on {when(a.expires_at)} (IST) if nobody decides."],
                ("Review the approval", link(url, "/approvals")))


def _approvals_decided(session: Session, people: list[User], since: dt.datetime,
                       url: str) -> Iterable[tuple[str, str, User, Email]]:
    rows = session.scalars(select(ApprovalRequest).where(
        ApprovalRequest.status.in_([ApprovalStatus.APPROVED, ApprovalStatus.REJECTED,
                                    ApprovalStatus.EXECUTED]),
        ApprovalRequest.decided_at >= since))
    by_id = {p.id: p for p in people}
    for a in rows:
        requester = by_id.get(a.requested_by_user_id)
        if requester is None:
            continue
        decider = by_id.get(a.decided_by_user_id or -1)
        verdict = "Rejected" if a.status == ApprovalStatus.REJECTED else "Approved"
        subject = approval_subject(session, a) or words(a.action_type)
        lines = [f"{decider.display_name if decider else 'A manager'} "
                 f"{verdict.lower()} your request: {subject}."]
        if a.decision_note:
            lines.append(f"Note: {a.decision_note}")
        if verdict == "Approved":
            lines.append("FlowOps carries on with it now; the record shows the result.")
        target = f"/runs/{a.requested_by_run_id}" if a.requested_by_run_id else "/approvals"
        yield "approval_decided", f"approval_decided:{a.id}", requester, build(
            f"{verdict}: {subject}", lines, ("Open the record", link(url, target)))


def _escalations(session: Session, people: list[User], since: dt.datetime,
                 url: str) -> Iterable[tuple[str, str, User, Email]]:
    rows = session.scalars(select(Escalation).where(
        Escalation.status == EscalationStatus.OPEN, Escalation.created_at >= since))
    for e in rows:
        about = f"{(e.entity_type or 'case').replace('_', ' ')} {e.entity_id or ''}".strip()
        summary = CONTACT.sub("[contact removed]", str(e.details.get("summary") or ""))[:400]
        for person in people:
            if person.role != e.assigned_role:
                continue
            yield "escalation", f"escalation:{e.id}:{person.id}", person, build(
                f"Escalation for your team: {words(e.reason_code)} · {about}",
                [f"FlowOps handed a case to your team ({words(e.assigned_role).lower()}s): "
                 f"{words(e.reason_code).lower()} on {about}.",
                 *([f"Details: {summary}"] if summary else []),
                 "Acknowledge it when you start, and resolve it with a note."],
                ("Open the escalation queue", link(url, "/escalations")))


def _payouts_due(session: Session, people: list[User], since: dt.datetime,
                 url: str) -> Iterable[tuple[str, str, User, Email]]:
    rows = session.execute(
        select(RefundRequest, Company.name, Invoice.invoice_number)
        .join(Invoice, RefundRequest.invoice_id == Invoice.id)
        .join(Customer, Invoice.customer_id == Customer.id)
        .join(Company, Customer.company_id == Company.id)
        .outerjoin(RefundPayout, RefundPayout.refund_request_id == RefundRequest.id)
        .where(RefundRequest.status == RefundStatus.PROCESSING, RefundPayout.id.is_(None),
               RefundRequest.updated_at >= since)).all()
    payers = [p for p in people if p.role in (Role.FINANCE_ANALYST, Role.FINANCE_MANAGER)]
    for refund, company, invoice_number in rows:
        for person in payers:
            yield "payout_due", f"payout_due:{refund.id}:{person.id}", person, build(
                f"Refund to pay: {refund.refund_number} · {rupees(refund.amount)} · {company}",
                [f"Refund {refund.refund_number} of {rupees(refund.amount)} to {company} "
                 f"(invoice {invoice_number}) is approved.",
                 "Pay it from the company bank account, then record the bank reference (UTR) "
                 "in FlowOps. That completes the refund and closes the customer's ticket."],
                ("Record the payout",
                 link(url, f"/finance?tab=refunds&open={refund.refund_number}")))


def plan_notifications(session: Session, *, now: dt.datetime, settings: Settings) -> int:
    """Insert the emails that are due. The caller commits. Returns how many were new."""
    since = now - LOOKBACK
    people = _people(session)
    sources = [_approvals_requested, _approvals_decided, _escalations]
    if settings.payout_mode == "manual":
        sources.append(_payouts_due)
    new = 0
    for source in sources:
        for kind, key, person, content in source(session, people, since, settings.public_url):
            new += enqueue(session, kind=kind, key=key, user=person, email=person.email,
                           content=content, now=now)
    return new
