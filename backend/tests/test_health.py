"""Health checks and alerting (Phase 12, gap P7): each check with injected time and disk, alerts
fire once and recover once, repeats wait 6 h, webhooks and pings never crash the worker."""

import datetime as dt
import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import SystemClock
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.health import checks as hc
from app.health.alerts import beat, evaluate, http_post, ping_monitors
from app.health.checks import Check, run_checks
from app.models import DomainEvent, Notification, SystemAlert, SystemHeartbeat, User
from app.models.enums import EventStatus

NOW = dt.datetime.now(dt.UTC)


def _disk(free: int, total: int = 1000) -> Any:
    return lambda path: SimpleNamespace(f_bavail=free, f_blocks=total, f_frsize=4096)


def _set(db: Session, component: str, **values: Any) -> None:
    row = db.get(SystemHeartbeat, component) or SystemHeartbeat(component=component)
    for k, v in values.items():
        setattr(row, k, v)
    db.add(row)
    db.flush()


def _by_key(checks: list[Check]) -> dict[str, Check]:
    return {c.key: c for c in checks}


class Recorder:
    def __init__(self, ok: bool = True) -> None:
        self.calls: list[tuple[str, bytes | None]] = []
        self.ok = ok

    def __call__(self, url: str, body: bytes | None) -> bool:
        self.calls.append((url, body))
        return self.ok


def test_worker_heartbeat(db: Session) -> None:
    beat(db, "worker", now=NOW)
    assert hc.worker(db, NOW + dt.timedelta(seconds=90)).ok
    stale = hc.worker(db, NOW + dt.timedelta(minutes=3))
    assert not stale.ok and "stopped reporting" in stale.detail


def test_backup_checks(db: Session) -> None:
    _set(db, "backup", last_ok_at=NOW - dt.timedelta(hours=2), last_error_at=None,
         detail={"file": "flowops-x.dump", "free_kb": 50, "total_kb": 1000})
    checks = _by_key(hc.backup(db, NOW))
    assert checks["backup"].ok and "flowops-x.dump" in checks["backup"].detail
    assert not checks["backup_disk"].ok                     # 5 % free where backups go
    assert not _by_key(hc.backup(db, NOW + dt.timedelta(hours=25)))["backup"].ok   # > 26 h
    _set(db, "backup", last_error_at=NOW, detail={"error": "disk full", "free_kb": 500,
                                                  "total_kb": 1000})
    failed = _by_key(hc.backup(db, NOW + dt.timedelta(minutes=1)))["backup"]
    assert not failed.ok and "disk full" in failed.detail


def test_a_fresh_install_without_a_backup_is_not_an_alarm_yet(db: Session) -> None:
    # The seed world has no backup row (backups run only on the production stack).
    assert db.get(SystemHeartbeat, "backup") is None
    fresh = hc.backup(db, NOW)[0]
    old = hc.backup(db, NOW + dt.timedelta(days=400))[0]
    assert fresh.ok and not old.ok


def test_offsite_checks(db: Session, settings: Settings) -> None:
    assert hc.offsite(db, NOW, settings) == []                    # dev, not configured: silent
    prod = settings.model_copy(update={"env": "prod"})
    unset = hc.offsite(db, NOW, prod)[0]
    assert not unset.ok and "this server only" in unset.detail   # production without copies
    cfg = settings.model_copy(update={"offsite_remote": "flowops-backups/server1"})
    assert hc.offsite(db, NOW, cfg)[0].ok                         # waiting for the first backup
    _set(db, "backup", last_ok_at=NOW - dt.timedelta(hours=4), last_error_at=None,
         detail={"file": "flowops-b.dump"})
    late = hc.offsite(db, NOW, cfg)[0]
    assert not late.ok and "not off-site yet" in late.detail
    _set(db, "offsite", last_ok_at=NOW - dt.timedelta(hours=3), last_error_at=None,
         detail={"file": "flowops-b.dump", "bytes": 10})
    copied = hc.offsite(db, NOW, cfg)[0]
    assert copied.ok and "flowops-b.dump" in copied.detail and "encrypted" in copied.detail
    _set(db, "offsite", last_error_at=NOW, detail={"error": "access denied"})
    failed = hc.offsite(db, NOW + dt.timedelta(minutes=1), cfg)[0]
    assert not failed.ok and "access denied" in failed.detail


def test_outbox_checks(db: Session) -> None:
    db.add(DomainEvent(event_type="order.created", aggregate_type="order", aggregate_id=1,
                       payload={}, status=EventStatus.DEAD, available_at=NOW))
    db.add(DomainEvent(event_type="order.created", aggregate_type="order", aggregate_id=2,
                       payload={}, status=EventStatus.PENDING,
                       available_at=NOW - dt.timedelta(minutes=30)))
    db.flush()
    checks = _by_key(hc.outbox(db, NOW))
    assert not checks["outbox_dead"].ok and not checks["outbox_stuck"].ok
    assert _by_key(hc.outbox(db, NOW + dt.timedelta(days=8)))["outbox_dead"].ok   # aged out


def test_email_checks(db: Session, settings: Settings) -> None:
    prod = settings.model_copy(update={"env": "prod"})
    assert not _by_key(hc.email(db, NOW, prod))["email_configured"].ok
    assert _by_key(hc.email(db, NOW, settings))["email_configured"].ok    # dev: no alarm
    db.add(Notification(kind="test", dedupe_key="dead:1", recipient_email="x@example.in",
                        subject="s", body_text="t", body_html="h", status="dead", attempts=5))
    db.flush()
    assert not _by_key(hc.email(db, NOW, settings))["email_dead"].ok


def test_disk_check() -> None:
    assert hc.disk(_disk(500)).ok
    low = hc.disk(_disk(50))
    assert not low.ok and "5%" in low.detail


def test_an_alert_fires_once_repeats_after_six_hours_and_resolves_once(
        db: Session, settings: Settings) -> None:
    # Its own key: test_entry_points runs the real worker once against this database, and on a
    # nearly full dev disk that commits a firing "disk" alert (and its emails) for real.
    key = "disk_alert_test"
    hook = Recorder()
    cfg = settings.model_copy(update={"alert_webhook_url": SecretStr("https://hooks.example.in/T1")})
    bad, good = Check(key, "Server disk space", False, "4% free."), \
        Check(key, "Server disk space", True, "40% free.")
    assert evaluate(db, [bad], now=NOW, settings=cfg, post=hook).fired == [key]
    assert evaluate(db, [bad], now=NOW + dt.timedelta(hours=1), settings=cfg, post=hook).fired == []
    assert evaluate(db, [bad], now=NOW + dt.timedelta(hours=1), settings=cfg,
                    post=hook).repeated == []
    assert evaluate(db, [bad], now=NOW + dt.timedelta(hours=6), settings=cfg,
                    post=hook).repeated == [key]
    assert evaluate(db, [good], now=NOW + dt.timedelta(hours=7), settings=cfg,
                    post=hook).resolved == [key]
    assert evaluate(db, [good], now=NOW + dt.timedelta(hours=8), settings=cfg,
                    post=hook).resolved == []
    texts = [json.loads(body or b"{}")["text"] for _, body in hook.calls]
    assert texts[0].startswith("Problem: Server disk space") and len(texts) == 3
    assert texts[-1].startswith("Resolved:")
    admins = set(db.scalars(select(User.email).where(User.role == "admin",
                                                      User.is_active.is_(True))))
    alert_mail = db.scalars(select(Notification).where(
        Notification.kind == "alert", Notification.dedupe_key.like(f"alert:{key}:%"))).all()
    assert {n.recipient_email for n in alert_mail} == admins
    assert len(alert_mail) == 3 * len(admins)
    row = db.get(SystemAlert, key)
    assert row is not None and not row.firing


def test_the_ping_and_the_backup_ping(db: Session, settings: Settings) -> None:
    cfg = settings.model_copy(update={"healthcheck_ping_url": SecretStr("https://hc-ping.com/alive"),
                                      "backup_ping_url": SecretStr("https://hc-ping.com/backup")})
    _set(db, "backup", last_ok_at=NOW, detail={})
    calls = Recorder()
    ping_monitors(db, settings=cfg, post=calls)
    ping_monitors(db, settings=cfg, post=calls)              # same backup: pinged once
    urls = [u for u, _ in calls.calls]
    assert urls.count("https://hc-ping.com/alive") == 2
    assert urls.count("https://hc-ping.com/backup") == 1
    _set(db, "backup", last_ok_at=NOW + dt.timedelta(days=1))
    ping_monitors(db, settings=cfg, post=calls)
    assert [u for u, _ in calls.calls].count("https://hc-ping.com/backup") == 2


def test_the_backup_ping_waits_for_the_offsite_copy(db: Session, settings: Settings) -> None:
    cfg = settings.model_copy(update={"backup_ping_url": SecretStr("https://hc-ping.com/backup"),
                                      "offsite_remote": "flowops-backups/server1"})
    _set(db, "backup", last_ok_at=NOW, detail={"file": "flowops-c.dump"})
    calls = Recorder()
    ping_monitors(db, settings=cfg, post=calls)
    assert calls.calls == []                                      # on this server only, so far
    _set(db, "offsite", last_ok_at=NOW, detail={"file": "flowops-c.dump"})
    ping_monitors(db, settings=cfg, post=calls)
    assert [u for u, _ in calls.calls] == ["https://hc-ping.com/backup"]


def test_an_unreachable_monitor_is_survived() -> None:
    assert http_post("http://127.0.0.1:9/ping", None) is False        # closed port: logged only


def test_run_checks_lists_everything(db: Session, settings: Settings) -> None:
    keys = {c.key for c in run_checks(db, now=NOW, settings=settings.model_copy(
        update={"payout_mode": "manual"}), statvfs=_disk(500))}
    assert {"worker", "backup", "outbox_dead", "outbox_stuck", "email_configured", "email_dead",
            "payouts_overdue", "disk"} <= keys


@pytest.mark.parametrize(("who", "status"), [("admin", 200), ("finance.manager1", 403)])
def test_system_page_is_for_admins(client: TestClient, db: Session, who: str, status: int) -> None:
    user = db.scalars(select(User).where(User.email == f"{who}@flowops.local")).one()
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=get_settings(), clock=SystemClock())
    r = client.get("/api/v1/admin/system", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == status, r.text
    if status == 200:
        body = r.json()
        assert body["version"] and {c["key"] for c in body["checks"]} >= {"worker", "disk"}
