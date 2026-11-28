"""What "healthy" means for a FlowOps server, as a list of checks.

Each check reads the database (or the disk) and says ok or not, in words an administrator can act
on. The worker turns failing checks into alerts (``alerts.py``); the System health page shows the
same list. Time and disk are injectable, so every check is testable.
"""

import datetime as dt
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import DomainEvent, Notification, RefundPayout, RefundRequest, SystemHeartbeat, User
from app.models.enums import EventStatus, NotificationStatus, RefundStatus

WORKER_STALE = dt.timedelta(minutes=2)
BACKUP_STALE = dt.timedelta(hours=26)
OUTBOX_STUCK = dt.timedelta(minutes=10)
OFFSITE_LATE = dt.timedelta(hours=3)     # a new backup should be off-site well before this
RECENT = dt.timedelta(days=7)          # dead items older than this no longer keep an alert firing
MIN_FREE = 0.10

StatVfs = Callable[[str], Any]


@dataclass(frozen=True)
class Check:
    key: str
    label: str
    ok: bool
    detail: str


def _ago(now: dt.datetime, then: dt.datetime) -> str:
    minutes = int((now - then).total_seconds() // 60)
    if minutes < 2:
        return "just now"
    if minutes < 120:
        return f"{minutes} min ago"
    hours = minutes // 60
    return f"{hours} h ago" if hours < 48 else f"{hours // 24} days ago"


def _heartbeat(session: Session, component: str) -> SystemHeartbeat | None:
    return session.get(SystemHeartbeat, component, populate_existing=True)


def worker(session: Session, now: dt.datetime) -> Check:
    hb = _heartbeat(session, "worker")
    if hb is None or hb.last_ok_at is None:
        return Check("worker", "Background worker", False,
                     "The worker has never reported in: emails, payout checks and event delivery "
                     "are not running. Check `docker compose ps` and the worker's logs.")
    ok = now - hb.last_ok_at <= WORKER_STALE
    return Check("worker", "Background worker", ok,
                 f"Last seen {_ago(now, hb.last_ok_at)}." if ok else
                 f"The worker stopped reporting {_ago(now, hb.last_ok_at)}: restart it "
                 "(`docker compose up -d worker`) and check its logs.")


def backup(session: Session, now: dt.datetime) -> list[Check]:
    hb = _heartbeat(session, "backup")
    label = "Nightly backup"
    if hb is None or hb.last_ok_at is None:
        installed = session.scalar(select(func.min(User.created_at)).where(User.role != "system"))
        young = installed is None or now - installed < BACKUP_STALE
        detail = ("No backup has run yet; the first one runs at FLOWOPS_BACKUP_TIME."
                  if young else "No backup has ever succeeded. Run deploy/backup-now.sh and read "
                  "the backup service's logs.")
        if hb is not None and hb.last_error_at is not None:
            detail = f"The last backup failed {_ago(now, hb.last_error_at)}: " \
                     f"{hb.detail.get('error', 'see the backup logs')}"
            young = False
        return [Check("backup", label, young, detail)]
    checks = []
    failed_since = hb.last_error_at is not None and hb.last_error_at > hb.last_ok_at
    stale = now - hb.last_ok_at > BACKUP_STALE
    if failed_since:
        detail = (f"The last backup failed {_ago(now, hb.last_error_at)}"  # type: ignore[arg-type]
                  f" ({hb.detail.get('error', 'see the backup logs')}); the last good one was "
                  f"{_ago(now, hb.last_ok_at)}.")
    elif stale:
        detail = (f"The last good backup was {_ago(now, hb.last_ok_at)}. Is the backup service "
                  "running? Run deploy/backup-now.sh.")
    else:
        detail = f"Last good backup {_ago(now, hb.last_ok_at)}: {hb.detail.get('file', '')}".strip()
    checks.append(Check("backup", label, not (failed_since or stale), detail))
    free, total = hb.detail.get("free_kb"), hb.detail.get("total_kb")
    if isinstance(free, int) and isinstance(total, int) and total > 0:
        share = free / total
        checks.append(Check("backup_disk", "Backup disk space", share >= MIN_FREE,
                            f"{share:.0%} free where backups are written ({free // 1024**2} GB)."
                            + ("" if share >= MIN_FREE else " Free space or copy old backups "
                               "off the server before the next backup fails.")))
    return checks


def offsite(session: Session, now: dt.datetime, settings: Settings) -> list[Check]:
    label = "Off-site copies"
    if not settings.offsite_remote:
        if settings.env != "prod":
            return []
        return [Check("offsite", label, False,
                      "Backups stay on this server only: losing its disk loses them. Set "
                      "FLOWOPS_OFFSITE_* in deploy/.env (RUNBOOK \"Off-site copies\").")]
    hb, backup_hb = _heartbeat(session, "offsite"), _heartbeat(session, "backup")
    if hb is not None and hb.last_error_at is not None and (
            hb.last_ok_at is None or hb.last_error_at > hb.last_ok_at):
        return [Check("offsite", label, False,
                      f"The last off-site copy failed {_ago(now, hb.last_error_at)}: "
                      f"{hb.detail.get('error', 'see the offsite service logs')}")]
    latest = backup_hb.detail.get("file") if backup_hb and backup_hb.last_ok_at else None
    copied = hb.detail.get("file") if hb and hb.last_ok_at else None
    if latest and copied != latest and backup_hb is not None and backup_hb.last_ok_at \
            and now - backup_hb.last_ok_at > OFFSITE_LATE:
        return [Check("offsite", label, False,
                      f"The backup of {_ago(now, backup_hb.last_ok_at)} is not off-site yet. Is "
                      "the offsite service running? (`docker compose logs offsite`)")]
    if hb is None or hb.last_ok_at is None:
        return [Check("offsite", label, True, "Waiting for the first backup to copy.")]
    return [Check("offsite", label, True,
                  f"Last copy {_ago(now, hb.last_ok_at)}: {copied} to {settings.offsite_remote}, "
                  "encrypted.")]


def outbox(session: Session, now: dt.datetime) -> list[Check]:
    dead = session.scalar(select(func.count()).select_from(DomainEvent).where(
        DomainEvent.status == EventStatus.DEAD, DomainEvent.available_at >= now - RECENT)) or 0
    stuck = session.scalar(select(func.count()).select_from(DomainEvent).where(
        DomainEvent.status.in_([EventStatus.PENDING, EventStatus.FAILED]),
        DomainEvent.available_at < now - OUTBOX_STUCK)) or 0
    return [
        Check("outbox_dead", "Undelivered events", dead == 0,
              "None in the last 7 days." if dead == 0 else
              f"{dead} event(s) failed for good in the last 7 days; each has an escalation for "
              "finance managers (RUNBOOK \"Undelivered events\")."),
        Check("outbox_stuck", "Event delivery", stuck == 0,
              "Up to date." if stuck == 0 else
              f"{stuck} event(s) waiting more than 10 minutes: is the worker running?"),
    ]


def email(session: Session, now: dt.datetime, settings: Settings) -> list[Check]:
    checks = [Check("email_configured", "Email", settings.email_enabled or settings.env != "prod",
                    f"Sending through {settings.smtp_host}." if settings.email_enabled else
                    "Email is not configured: nobody is told about approvals, escalations, "
                    "payouts or alerts, and nobody can reset a forgotten password. Set "
                    "FLOWOPS_SMTP_* in deploy/.env (RUNBOOK \"Email\").")]
    dead = session.scalar(select(func.count()).select_from(Notification).where(
        Notification.status == NotificationStatus.DEAD,
        Notification.updated_at >= now - RECENT)) or 0
    checks.append(Check("email_dead", "Email delivery", dead == 0,
                        "No undeliverable emails in the last 7 days." if dead == 0 else
                        f"{dead} email(s) could not be delivered after 5 tries; see the list "
                        "below and the SMTP settings."))
    return checks


def payouts(session: Session, now: dt.datetime, settings: Settings) -> list[Check]:
    if settings.payout_mode != "manual":
        return []
    overdue = session.scalar(
        select(func.count()).select_from(RefundRequest)
        .outerjoin(RefundPayout, RefundPayout.refund_request_id == RefundRequest.id)
        .where(RefundRequest.status == RefundStatus.PROCESSING, RefundPayout.id.is_(None),
               RefundRequest.updated_at < now - dt.timedelta(hours=settings.payout_overdue_hours))
    ) or 0
    return [Check("payouts_overdue", "Refund payouts", overdue == 0,
                  "No approved refund is waiting too long." if overdue == 0 else
                  f"{overdue} approved refund(s) not paid within "
                  f"{settings.payout_overdue_hours} h: Finance > Refunds > Payout due.")]


def disk(statvfs: StatVfs = os.statvfs, path: str = "/") -> Check:
    try:
        st = statvfs(path)
    except OSError as exc:
        return Check("disk", "Server disk space", True, f"Could not read disk usage: {exc}")
    share = st.f_bavail / st.f_blocks if st.f_blocks else 1.0
    free_gb = st.f_bavail * st.f_frsize / 1024**3
    return Check("disk", "Server disk space", share >= MIN_FREE,
                 f"{share:.0%} free ({free_gb:.1f} GB)." + ("" if share >= MIN_FREE else
                 " Logs, Docker images or backups are filling the disk (RUNBOOK \"Disk full\")."))


def run_checks(session: Session, *, now: dt.datetime, settings: Settings,
               statvfs: StatVfs = os.statvfs) -> list[Check]:
    return [worker(session, now), *backup(session, now), *offsite(session, now, settings),
            *outbox(session, now),
            *email(session, now, settings), *payouts(session, now, settings), disk(statvfs)]
