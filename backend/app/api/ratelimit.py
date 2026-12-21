"""Request rate limiting (owner decision 2026-11-21: per user on writes, per IP on login).

Fixed-window counters keyed by client and request class:

=================  ==================================  =============================
class              key                                 default limit
=================  ==================================  =============================
``login``          client IP (sign-in, MFA code, reset)  10 per minute
``runs``           user (or IP if no valid token)      20 per minute (LLM cost)
``write``          user (or IP)                        60 per minute
``read``           user (or IP)                        600 per minute
``enquiry``        client IP (public website form)     5 per hour
``enquiries_all``  everyone together (same form)       100 per day
=================  ==================================  =============================

Over the limit the API answers ``429 RATE_LIMITED`` (problem+json) with ``Retry-After``: seconds
until the window ends. Health probes are never limited.

The user id comes from the bearer token's signature check only (no database read), so a forged
token cannot borrow another user's budget: an invalid token is counted against the client IP.
The client IP is ``request.client.host``. Behind the production reverse proxy, uvicorn's
``--proxy-headers`` sets it from ``X-Forwarded-For`` (trusted because the API port is reachable
only from the proxy, see ``deploy/compose.yaml``).

Counters live in PostgreSQL (``rate_limit_buckets``, one upserted row per key), so every API
worker shares them and a restart does not reset a brute-force attempt. ``MemoryStore`` is for
tests. An IPv6 address counts as its /64 network, the block one customer usually gets: otherwise
one person has 2^64 fresh addresses. A fixed window can admit up to twice the limit across a
window boundary; for abuse protection that is acceptable and much simpler than a sliding log.
"""

import datetime as dt
import ipaddress
import math
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.concurrency import run_in_threadpool

from app.api.errors import problem, unavailable
from app.core.config import Settings
from app.core.errors import UnauthenticatedError
from app.core.security import decode_access_token
from app.observability.logging import get_logger

log = get_logger("ratelimit")
EXEMPT_PATHS = frozenset({"/healthz", "/readyz"})
LOGIN_PATH = "/api/v1/auth/login"
# Public endpoints that take an email or a secret: limited per IP with sign-in's budget.
LOGIN_LIKE = frozenset({LOGIN_PATH, "/api/v1/auth/password-reset/request",
                        "/api/v1/auth/password-reset/confirm", "/api/v1/auth/mfa/verify"})
RUNS_PATH = "/api/v1/workflow-runs"
ENQUIRY_PATH = "/api/v1/public/enquiries"
IP_ONLY = frozenset({"login", "enquiry"})        # a signed-in caller gets no separate budget
HOUR, DAY = 3600, 86_400


@dataclass(frozen=True)
class Limit:
    name: str
    capacity: int
    window_seconds: int = 60


class Store(Protocol):
    def hit(self, key: str, window_start: dt.datetime) -> int:
        """Count one request for ``key`` in the window starting at ``window_start``; return the
        count in that window including this request."""


class PostgresStore:
    _UPSERT = text("""
        INSERT INTO rate_limit_buckets (key, window_start, count) VALUES (:key, :start, 1)
        ON CONFLICT (key) DO UPDATE SET
            count = CASE WHEN rate_limit_buckets.window_start = EXCLUDED.window_start
                         THEN rate_limit_buckets.count + 1 ELSE 1 END,
            window_start = EXCLUDED.window_start
        RETURNING count""")

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def hit(self, key: str, window_start: dt.datetime) -> int:
        # Own short transaction: a 429 or a failed request must still count.
        with self.engine.begin() as conn:
            return int(conn.execute(self._UPSERT, {"key": key, "start": window_start}).scalar_one())


class MemoryStore:
    def __init__(self) -> None:
        self._buckets: dict[str, tuple[dt.datetime, int]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, window_start: dt.datetime) -> int:
        with self._lock:
            start, count = self._buckets.get(key, (window_start, 0))
            count = count + 1 if start == window_start else 1
            self._buckets[key] = (window_start, count)
            return count


@dataclass(frozen=True)
class Decision:
    allowed: bool
    limit: Limit
    retry_after: int


def client_network(host: str) -> str:
    """The address to count: an IPv4 address itself, an IPv6 address's /64 network."""
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return host
    if isinstance(address, ipaddress.IPv4Address):
        return str(address)
    if address.ipv4_mapped is not None:
        return str(address.ipv4_mapped)
    return str(ipaddress.ip_network((address, 64), strict=False))


def _window(seconds: int) -> str:
    return {HOUR: "hour", DAY: "day"}.get(seconds, f"{seconds} s")


def limit_reached(decision: Decision, detail: str | None = None) -> JSONResponse:
    """The one 429 shape: problem+json with ``Retry-After``."""
    limit = decision.limit
    return problem(
        status=429, code="RATE_LIMITED", title="Too many requests",
        detail=detail or f"limit of {limit.capacity} {limit.name} requests per "
                         f"{_window(limit.window_seconds)} reached; retry in "
                         f"{decision.retry_after} s",
        retry_after=decision.retry_after)


class RateLimiter:
    def __init__(self, store: Store, settings: Settings,
                 now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC)) -> None:
        self.store, self.settings, self.now = store, settings, now
        self.limits = {
            "login": Limit("login", settings.rate_limit_login_per_minute),
            "runs": Limit("runs", settings.rate_limit_runs_per_minute),
            "write": Limit("write", settings.rate_limit_writes_per_minute),
            "read": Limit("read", settings.rate_limit_reads_per_minute),
            "enquiry": Limit("enquiry", settings.public_enquiries_per_hour, HOUR),
            # Checked by the route after validation, so junk requests cannot use it up.
            "enquiries_all": Limit("enquiries_all", settings.public_enquiries_per_day, DAY),
        }

    def classify(self, method: str, path: str) -> Limit | None:
        if path in EXEMPT_PATHS or not path.startswith("/api/"):
            return None
        if method == "POST" and path in LOGIN_LIKE:
            return self.limits["login"]
        if method == "POST" and path == RUNS_PATH:
            return self.limits["runs"]
        if method == "POST" and path == ENQUIRY_PATH:
            return self.limits["enquiry"]
        if method in ("GET", "HEAD", "OPTIONS"):
            return self.limits["read"]
        return self.limits["write"]

    def client_key(self, request: Request, limit: Limit) -> str:
        ip = client_network(request.client.host if request.client else "unknown")
        if limit.name not in IP_ONLY:
            auth = request.headers.get("authorization", "")
            if auth.lower().startswith("bearer "):
                try:
                    user_id, _ = decode_access_token(auth[7:], settings=self.settings)
                    return f"{limit.name}:user:{user_id}"
                except UnauthenticatedError:
                    pass
        return f"{limit.name}:ip:{ip}"

    def check(self, key: str, limit: Limit) -> Decision:
        now = self.now()
        epoch = now.timestamp()
        start_epoch = math.floor(epoch / limit.window_seconds) * limit.window_seconds
        window_start = dt.datetime.fromtimestamp(start_epoch, dt.UTC)
        count = self.store.hit(key, window_start)
        retry_after = max(1, math.ceil(start_epoch + limit.window_seconds - epoch))
        return Decision(count <= limit.capacity, limit, retry_after)


def install_rate_limiting(app: FastAPI, limiter: RateLimiter) -> None:
    @app.middleware("http")
    async def rate_limit(request: Request,
                         call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        limit = limiter.classify(request.method, request.url.path)
        if limit is None:
            return await call_next(request)
        key = limiter.client_key(request, limit)
        try:
            decision = await run_in_threadpool(limiter.check, key, limit)
        except (OperationalError, PoolTimeoutError):
            # The counters live in PostgreSQL. If it is down or every connection is busy, the
            # request could not succeed anyway: answer the typed 503 here (exception handlers do
            # not cover middleware, so this would otherwise be a bare 500).
            log.warning("rate_limit_store_unavailable", path=request.url.path)
            return unavailable(limiter.settings.retry_after_seconds,
                               detail="the server is busy or its database is unavailable; "
                                      "retry shortly")
        if not decision.allowed:
            log.warning("rate_limited", limit=limit.name, key=key.split(":", 1)[1],
                        path=request.url.path)
            return limit_reached(decision)
        return await call_next(request)
