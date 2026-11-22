"""Concurrency guard: when the API is saturated it says so at once, instead of letting requests
queue until clients time out (Phase 11, gap P14: "when site is overloaded gives error and do not
work properly").

Each worker process admits at most ``max_concurrent_requests`` requests at a time. A request that
finds no free slot waits up to ``overload_queue_seconds`` (a short burst is absorbed), then gets
``503 OVERLOADED`` as problem+json with ``Retry-After``. The dashboard shows "busy, retrying in
N s" and retries reads by itself; writes are never retried automatically.

Liveness and readiness probes skip the guard, so a busy server is not mistaken for a dead one and
restarted in the middle of its work.
"""

import asyncio
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from app.api.errors import unavailable
from app.observability.logging import get_logger

log = get_logger(__name__)
EXEMPT = frozenset({"/healthz", "/readyz"})


class ConcurrencyGuard:
    def __init__(self, limit: int, queue_seconds: float) -> None:
        self.limit, self.queue_seconds = limit, queue_seconds
        self._slots = asyncio.Semaphore(limit)
        self.in_flight = 0
        self.rejected = 0

    async def acquire(self) -> bool:
        if not self._slots.locked():
            await self._slots.acquire()          # a free slot: returns without suspending
        elif self.queue_seconds > 0:
            try:
                await asyncio.wait_for(self._slots.acquire(), timeout=self.queue_seconds)
            except TimeoutError:
                self.rejected += 1
                return False
        else:
            self.rejected += 1
            return False
        self.in_flight += 1
        return True

    def release(self) -> None:
        self.in_flight -= 1
        self._slots.release()


def install_concurrency_guard(app: FastAPI, guard: ConcurrencyGuard, retry_after: int) -> None:
    @app.middleware("http")
    async def concurrency_guard(request: Request,
                                call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.url.path in EXEMPT:
            return await call_next(request)
        if not await guard.acquire():
            log.warning("overloaded", path=request.url.path, limit=guard.limit,
                        rejected=guard.rejected)
            return unavailable(retry_after, code="OVERLOADED",
                               detail="the server is busy; retry in a few seconds")
        try:
            return await call_next(request)
        finally:
            guard.release()
