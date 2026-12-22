"""Operator commands of the public demo:  python -m app.demo sync | reset | status

``sync`` runs at every start (deploy/compose.yaml, after the migrations): it marks an empty
database as a demo when FLOWOPS_DEMO_MODE is on, removes the marker when it is off, and fails when
the database already holds records. ``reset`` restores the sample data now instead of at the next
scheduled time; the same two conditions apply as for the schedule. Both use the owner role.
"""

import argparse
import datetime as dt
import sys

from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.errors import FlowOpsError
from app.database.session import get_engine, session_scope
from app.demo.reset import reset, sync
from app.demo.schedule import next_boundary
from app.models import DemoInstall
from app.observability.logging import configure_logging


def main() -> None:
    parser = argparse.ArgumentParser(description="Public demo: mark, reset, status")
    parser.add_argument("command", choices=("sync", "reset", "status"))
    parser.add_argument("--test", action="store_true", help="use the test database")
    args = parser.parse_args()
    configure_logging()
    settings, clock = get_settings(), SystemClock()
    engine = get_engine("owner", test=args.test)
    try:
        if args.command == "sync":
            print(sync(engine, settings=settings, clock=clock))
        elif args.command == "reset":
            print(reset(engine, settings=settings, clock=clock))
        else:
            with session_scope(engine) as session:
                marker = session.get(DemoInstall, "demo")
                print(f"demo mode: {'on' if settings.demo_mode else 'off'}; this database "
                      + (f"is a demo (marked {marker.marked_at.astimezone(dt.UTC):%Y-%m-%d %H:%M}"
                         " UTC, last reset "
                         f"{marker.last_reset_at.astimezone(dt.UTC):%Y-%m-%d %H:%M} UTC, "
                         f"{marker.resets} resets)"
                         if marker else "is not a demo and cannot be reset"))
                if marker and settings.demo_mode:
                    due = next_boundary(clock.now(), settings.demo_reset_hours)
                    print(f"next reset: {due:%Y-%m-%d %H:%M} UTC")
    except FlowOpsError as exc:
        sys.exit(f"refused: {exc.detail}")


if __name__ == "__main__":
    main()
