"""When the demo's sample data is restored: at fixed UTC times, every ``hours`` hours.

Computed from the clock alone, so the banner, the guest token's expiry and the worker agree
without asking each other, and a restart never moves the schedule.
"""

import datetime as dt


def last_boundary(now: dt.datetime, hours: int) -> dt.datetime:
    """The latest scheduled reset time that is not after ``now``. ``hours`` divides 24."""
    utc = now.astimezone(dt.UTC)
    return utc.replace(hour=utc.hour - utc.hour % hours, minute=0, second=0, microsecond=0)


def next_boundary(now: dt.datetime, hours: int) -> dt.datetime:
    return last_boundary(now, hours) + dt.timedelta(hours=hours)
