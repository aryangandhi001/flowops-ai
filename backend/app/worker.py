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

from app.core.clock import SystemClock
from app.core.config import get_settings
from app.database.session import get_engine, make_session_factory
from app.gateway.factory import build_gateway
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


def tick(*, test: bool = False, reconcile: bool = True) -> Tick:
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
    return Tick(events, settled)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="run one tick and exit")
    parser.add_argument("--interval", type=float, default=2.0, help="seconds between ticks")
    parser.add_argument("--reconcile-every", type=int, default=30, help="ticks between payout "
                        "reconciliations")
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
        result = tick(test=test, reconcile=n % args.reconcile_every == 0)
        if result.events or result.payouts_settled:
            log.info("worker_tick", events=result.events, payouts_settled=result.payouts_settled)
        n += 1
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
