"""Background worker: ``python -m app.worker [--once]``.

One loop, two jobs (docs/architecture/01-architecture.md §2):
* the outbox dispatcher (cross-department follow-ups such as order.created -> invoice);
* the stuck-payout reconciler, less often.

The worker is the same codebase as the API, run in a different process role. Stopping it is safe
at any point: events are claimed and processed in their own transactions, and every handler is
idempotent.
"""

import argparse
import datetime as dt
import signal
import time
from dataclasses import dataclass

import structlog
from sqlalchemy.orm import Session

from app.core.clock import SystemClock
from app.core.config import Settings, get_settings
from app.database.session import get_engine, make_session_factory
from app.gateway.factory import build_gateway
from app.health.alerts import beat, evaluate, ping_monitors
from app.health.checks import run_checks
from app.notifications.planner import plan_notifications
from app.notifications.sender import send_due, transport_for
from app.observability.logging import configure_logging, get_logger
from app.outbox.dispatcher import OutboxDispatcher
from app.outbox.reconciler import reconcile_stuck_payouts
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor

log = get_logger("worker")


@dataclass
class Tick:
    events: int
    payouts_settled: int
    emails_sent: int = 0


def notify(session: Session, settings: Settings, clock: SystemClock) -> int:
    """Plan new emails (approvals, escalations, payouts due) and send the due ones. A failure here
    is logged and never stops the worker's other duties."""
    try:
        now = clock.now()
        plan_notifications(session, now=now, settings=settings)
        session.commit()
        return send_due(session, transport_for(settings), now=now, settings=settings).sent
    except Exception:
        session.rollback()
        log.exception("notifications_failed")
        return 0


def health(session: Session, settings: Settings, clock: SystemClock, *, checks: bool) -> None:
    """Heartbeat (every 30 s); checks, alerts and outside pings (every minute). Never fatal."""
    try:
        now = clock.now()
        beat(session, "worker", now=now)
        session.commit()
        if checks:
            evaluate(session, run_checks(session, now=now, settings=settings), now=now,
                     settings=settings)
            ping_monitors(session, settings=settings)
            session.commit()
    except Exception:
        session.rollback()
        log.exception("health_step_failed")


def tick(*, test: bool = False, reconcile: bool = True, emails: bool = False,
         heartbeat: bool = False, checks: bool = False) -> Tick:
    """One pass. ``main`` decides which periodic steps run on this tick; called directly (tests),
    only the outbox and the reconciler run."""
    structlog.contextvars.clear_contextvars()       # nothing carries over from the last tick
    engine = get_engine("app", test=test)
    clock = SystemClock()
    settings = get_settings()
    executor = ToolExecutor(default_registry(), clock=clock,
                            gateway=build_gateway(settings, engine))
    with make_session_factory(engine)() as session:
        events = OutboxDispatcher(executor, clock=clock).dispatch_once(session)
        settled = 0
        if reconcile:
            settled = len(reconcile_stuck_payouts(
                session, executor, clock=clock,
                overdue_after=dt.timedelta(hours=settings.payout_overdue_hours)).settled)
        if heartbeat or checks:
            health(session, settings, clock, checks=checks)
        sent = notify(session, settings, clock) if emails else 0
    return Tick(events, settled, sent)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="run one tick and exit")
    parser.add_argument("--interval", type=float, default=2.0, help="seconds between ticks")
    parser.add_argument("--reconcile-every", type=int, default=30, help="ticks between payout "
                        "reconciliations")
    parser.add_argument("--notify-every", type=int, default=8, help="ticks between email "
                        "planning and sending (about 15 s at the default interval)")
    parser.add_argument("--heartbeat-every", type=int, default=15, help="ticks between worker "
                        "heartbeats (about 30 s)")
    parser.add_argument("--checks-every", type=int, default=30, help="ticks between health "
                        "checks, alerts and monitor pings (about 1 min)")
    args = parser.parse_args()
    configure_logging()
    test = get_settings().env == "test"
    stop = False

    def _stop(*_: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    n = 0
    while not stop:
        result = tick(test=test, reconcile=n % args.reconcile_every == 0,
                      emails=n % args.notify_every == 0,
                      heartbeat=n % args.heartbeat_every == 0,
                      checks=n % args.checks_every == 0)
        if result.events or result.payouts_settled or result.emails_sent:
            log.info("worker_tick", events=result.events, payouts_settled=result.payouts_settled,
                     emails_sent=result.emails_sent)
        n += 1
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
