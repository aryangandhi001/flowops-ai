"""Injectable clock.

Business rules depend on time ("refundable within 30 days of delivery", "approval expires
after 72 hours"). Code that calls ``datetime.now()`` directly cannot be tested deterministically.
Everything time-dependent takes a ``Clock``; production uses ``SystemClock`` and tests and
benchmark scenarios use ``FrozenClock``. All times are timezone-aware UTC.
"""

from datetime import UTC, datetime, timedelta
from typing import Protocol

# Where the business works: day boundaries in reports and charts (single-country MVP, INR).
BUSINESS_TIMEZONE = "Asia/Kolkata"


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FrozenClock:
    def __init__(self, at: datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("FrozenClock requires a timezone-aware datetime")
        self._now = at.astimezone(UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta
