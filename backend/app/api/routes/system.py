"""System health for administrators (Phase 12, gap P7): the same checks the worker alerts on, plus
what an admin needs to act (emails that could not be delivered, the last backup, the version)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app import __version__
from app.api.deps import SessionDep, SettingsDep, require_permission
from app.core.clock import SystemClock
from app.core.security import Permission
from app.health.checks import run_checks
from app.models import Notification, SystemAlert, SystemHeartbeat, User
from app.models.enums import NotificationStatus
from app.schemas.views import DeadEmail, HealthCheckView, SystemStatus

router = APIRouter(prefix="/admin", tags=["admin"])
Admin = Annotated[User, Depends(require_permission(Permission.USER_MANAGE))]


@router.get("/system", response_model=SystemStatus)
def system_status(session: SessionDep, settings: SettingsDep, admin: Admin) -> SystemStatus:
    now = SystemClock().now()        # health is about real time, even with a demo business clock
    alerts = {a.condition: a for a in session.scalars(select(SystemAlert))}
    checks = [HealthCheckView(key=c.key, label=c.label, ok=c.ok, detail=c.detail,
                              since=alerts[c.key].since if c.key in alerts else None)
              for c in run_checks(session, now=now, settings=settings)]
    backup = session.get(SystemHeartbeat, "backup")
    worker = session.get(SystemHeartbeat, "worker")
    offsite = session.get(SystemHeartbeat, "offsite")
    retention = session.get(SystemHeartbeat, "retention")
    dead = session.scalars(select(Notification).where(
        Notification.status == NotificationStatus.DEAD)
        .order_by(Notification.updated_at.desc()).limit(20))
    return SystemStatus(
        version=__version__, payout_mode=settings.payout_mode,
        email_enabled=settings.email_enabled, smtp_host=settings.smtp_host or None,
        webhook_configured=bool(settings.alert_webhook_url.get_secret_value()),
        healthcheck_configured=bool(settings.healthcheck_ping_url.get_secret_value()),
        last_backup_at=backup.last_ok_at if backup else None,
        last_backup_file=str(backup.detail.get("file")) if backup and backup.detail.get("file")
        else None,
        offsite_remote=settings.offsite_remote or None,
        last_offsite_at=offsite.last_ok_at if offsite else None,
        last_retention_at=retention.last_ok_at if retention else None,
        retention_cleared={k: int(v) for k, v in (retention.detail if retention else {}).items()
                           if isinstance(v, int)},
        worker_last_seen=worker.last_ok_at if worker else None,
        checks=checks,
        dead_emails=[DeadEmail(id=n.id, kind=n.kind, recipient_email=n.recipient_email,
                               subject=n.subject, last_error=n.last_error,
                               updated_at=n.updated_at) for n in dead])
