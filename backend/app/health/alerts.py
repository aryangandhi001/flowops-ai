"""Turn failing health checks into alerts, and keep outside monitors informed.

Every minute the worker runs the checks. A check that starts failing emails every active admin and
posts to ``FLOWOPS_ALERT_WEBHOOK_URL`` (Slack-compatible ``{"text": ...}``) once; while it keeps
failing the message is repeated at most every 6 hours; when it recovers, one "resolved" message
goes out. State lives in ``system_alerts``, so a restart does not resend anything.

Outside monitors cover what an alert from inside cannot: the worker pings
``FLOWOPS_HEALTHCHECK_PING_URL`` every minute while it can reach the database (healthchecks.io
alerts the owner when the pings stop: server down, worker dead, database dead), and
``FLOWOPS_BACKUP_PING_URL`` once per new good backup (once it is off-site, when off-site copies
are configured). A failed ping or webhook is logged and never
stops the worker. Standard library only (urllib), 5 s timeouts.
"""

import datetime as dt
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import Role
from app.health.checks import Check
from app.models import SystemAlert, SystemHeartbeat, User
from app.notifications.content import build, link
from app.notifications.outbox import enqueue
from app.observability.logging import get_logger

log = get_logger("health")
REPEAT_AFTER = dt.timedelta(hours=6)
TIMEOUT_SECONDS = 5.0

Poster = Callable[[str, bytes | None], bool]


def http_post(url: str, body: bytes | None) -> bool:
    """POST ``body`` (JSON) or GET when ``body`` is None; True on a 2xx answer."""
    request = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET",
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": "FlowOps-worker"})
    try:
        # B310 (file: and custom schemes): Settings accepts only http(s), _only_web_addresses
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # nosec B310
            status: int = response.status
            return 200 <= status < 300
    except (urllib.error.URLError, OSError, ValueError) as exc:
        log.warning("outbound_call_failed", host=urllib.parse.urlparse(url).hostname,
                    error=f"{type(exc).__name__}: {exc}"[:200])
        return False


@dataclass
class AlertReport:
    fired: list[str] = field(default_factory=list)
    repeated: list[str] = field(default_factory=list)
    resolved: list[str] = field(default_factory=list)


def _tell(session: Session, *, check: Check, state: str, now: dt.datetime, settings: Settings,
          post: Poster) -> None:
    headline = {"firing": f"Problem: {check.label}", "repeat": f"Still a problem: {check.label}",
                "resolved": f"Resolved: {check.label}"}[state]
    lines = [check.detail if state != "resolved" else f"{check.label} is healthy again: "
             f"{check.detail}", f"Server: {settings.public_url or 'FlowOps'}."]
    content = build(f"[FlowOps] {headline}", lines,
                    ("Open System health", link(settings.public_url, "/system")),
                    footer="You get this because you are a FlowOps administrator.")
    admins = session.scalars(select(User).where(User.role == Role.ADMIN, User.is_active.is_(True)))
    for admin in admins:
        enqueue(session, kind="alert", key=f"alert:{check.key}:{state}:{now.isoformat()}",
                user=admin, email=admin.email, content=content, now=now)
    webhook = settings.alert_webhook_url.get_secret_value()
    if webhook:
        text = f"{headline}. {lines[0]}"
        post(webhook, json.dumps({"text": text[:3000]}).encode("utf-8"))


def evaluate(session: Session, checks: Sequence[Check], *, now: dt.datetime, settings: Settings,
             post: Poster = http_post) -> AlertReport:
    """Update ``system_alerts`` from ``checks`` and send what is due. The caller commits."""
    report = AlertReport()
    for check in checks:
        row = session.get(SystemAlert, check.key, with_for_update=True)
        if row is None:
            row = SystemAlert(condition=check.key, firing=False)
            session.add(row)
        if not check.ok:
            if not row.firing:
                row.firing, row.since, row.last_notified_at = True, now, now
                _tell(session, check=check, state="firing", now=now, settings=settings, post=post)
                report.fired.append(check.key)
            elif row.last_notified_at is None or now - row.last_notified_at >= REPEAT_AFTER:
                row.last_notified_at = now
                _tell(session, check=check, state="repeat", now=now, settings=settings, post=post)
                report.repeated.append(check.key)
        elif row.firing:
            row.firing, row.since, row.last_notified_at = False, None, now
            _tell(session, check=check, state="resolved", now=now, settings=settings, post=post)
            report.resolved.append(check.key)
        row.detail = check.detail[:500]
        row.updated_at = now
    session.flush()
    return report


def ping_monitors(session: Session, *, settings: Settings, post: Poster = http_post) -> None:
    """The "I am alive" ping, and one ping per new good backup (remembered in a heartbeat row)."""
    alive = settings.healthcheck_ping_url.get_secret_value()
    if alive:
        post(alive, None)
    backup_url = settings.backup_ping_url.get_secret_value()
    if not backup_url:
        return
    backup = session.get(SystemHeartbeat, "backup")
    if backup is None or backup.last_ok_at is None:
        return
    if settings.offsite_remote:
        # With off-site copies configured, a backup counts once it is safely off the server.
        offsite = session.get(SystemHeartbeat, "offsite")
        if offsite is None or offsite.last_ok_at is None \
                or offsite.detail.get("file") != backup.detail.get("file"):
            return
    pinged = session.get(SystemHeartbeat, "backup_ping", with_for_update=True)
    if pinged is not None and pinged.last_ok_at is not None \
            and pinged.last_ok_at >= backup.last_ok_at:
        return
    if post(backup_url, None):
        if pinged is None:
            pinged = SystemHeartbeat(component="backup_ping")
            session.add(pinged)
        pinged.last_ok_at = backup.last_ok_at
        session.flush()


def beat(session: Session, component: str, *, now: dt.datetime) -> None:
    """Record that ``component`` (the worker) is alive. The caller commits."""
    session.execute(insert(SystemHeartbeat).values(component=component, last_ok_at=now,
                                                   updated_at=now)
                    .on_conflict_do_update(index_elements=["component"],
                                           set_={"last_ok_at": now, "updated_at": now}))
