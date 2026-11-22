"""Phase 11, gap P14: overload and dependency failures give a fast, typed answer the dashboard can
act on (problem+json 503 with Retry-After), never a hang or a bare 500.

- the concurrency guard rejects a request that finds no free slot within the queue time;
- an exhausted connection pool is a 503, not SQLAlchemy's 30 s wait and a 500;
- PostgreSQL's statement_timeout is set for the application role and cancels runaway queries;
- the rate limiter's PostgreSQL counters failing is a 503 (middleware is outside the handlers).
"""

import asyncio
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.api.overload import ConcurrencyGuard
from app.core.clock import SystemClock
from app.core.config import Settings
from app.core.errors import DependencyUnavailableError
from app.core.security import create_access_token
from app.database.session import get_engine, make_session_factory
from app.main import create_app
from app.models import User


def _problem_503(response: httpx.Response, code: str, retry_after: int) -> None:
    assert response.status_code == 503, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["Retry-After"] == str(retry_after)
    body = response.json()
    assert body["code"] == code and body["retry_after"] == retry_after


def _token(db: Session, settings: Settings) -> dict[str, str]:
    user = db.scalars(select(User).where(User.email == "support.agent1@flowops.local")).one()
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=settings, clock=SystemClock())
    return {"Authorization": f"Bearer {token}"}


# --- concurrency guard ------------------------------------------------------------------------

def test_a_saturated_api_answers_overloaded_at_once_and_recovers(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={
        "max_concurrent_requests": 1, "overload_queue_seconds": 0.05,
        "rate_limit_enabled": False, "retry_after_seconds": 7}))
    release = asyncio.Event()

    @app.get("/api/v1/_slow")
    async def slow() -> dict[str, str]:
        await release.wait()
        return {"done": "yes"}

    async def scenario() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            first = asyncio.create_task(client.get("/api/v1/_slow"))
            while app.state.concurrency_guard.in_flight == 0:     # the slot is taken
                await asyncio.sleep(0.005)
            _problem_503(await client.get("/api/v1/auth/config"), "OVERLOADED", 7)
            # probes skip the guard: a busy server is not a dead one
            assert (await client.get("/healthz")).status_code == 200
            release.set()
            assert (await first).status_code == 200
            assert (await client.get("/api/v1/auth/config")).status_code == 200   # recovered
        assert app.state.concurrency_guard.rejected == 1
        assert app.state.concurrency_guard.in_flight == 0

    asyncio.run(scenario())


def test_a_short_burst_waits_for_a_slot_instead_of_failing() -> None:
    guard = ConcurrencyGuard(limit=1, queue_seconds=1.0)

    async def scenario() -> list[bool]:
        assert await guard.acquire()
        later = asyncio.create_task(guard.acquire())
        await asyncio.sleep(0.05)
        guard.release()                                  # the slot frees within the queue time
        return [await later, guard.rejected == 0]

    assert asyncio.run(scenario()) == [True, True]


def test_the_guard_can_be_switched_off(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"max_concurrent_requests": 0}))
    assert not hasattr(app.state, "concurrency_guard")


# --- database pool and statement timeout -------------------------------------------------------

def test_an_exhausted_connection_pool_is_a_fast_503(settings: Settings, db: Session) -> None:
    tiny = create_engine(settings.database_url(test=True), pool_size=1, max_overflow=0,
                         pool_timeout=0.2)
    app = create_app(settings.model_copy(update={"rate_limit_enabled": False,
                                                 "retry_after_seconds": 3}))

    def session_from_tiny_pool(_request: Request) -> Iterator[Session]:
        session = make_session_factory(tiny)()
        try:
            with session.begin():
                yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = session_from_tiny_pool
    headers = _token(db, settings)
    try:
        with tiny.connect() as held, TestClient(app) as client:   # the only connection is busy
            held.execute(text("SELECT 1"))
            _problem_503(client.get("/api/v1/support/tickets", headers=headers),
                         "DEPENDENCY_UNAVAILABLE", 3)
        with TestClient(app) as client:                           # free again: works
            assert client.get("/api/v1/support/tickets", headers=headers).status_code == 200
    finally:
        tiny.dispose()


def test_the_application_role_has_a_statement_timeout(settings: Settings) -> None:
    with get_engine("app", test=True).connect() as conn:
        shown = conn.execute(text("SHOW statement_timeout")).scalar_one()
    assert shown == f"{settings.db_statement_timeout_ms // 1000}s"
    with get_engine("owner", test=True).connect() as conn:       # migrations are not limited
        assert conn.execute(text("SHOW statement_timeout")).scalar_one() == "0"


def test_a_cancelled_query_is_an_operational_error_and_maps_to_503(settings: Settings) -> None:
    """PostgreSQL cancels the statement (QueryCanceled), which SQLAlchemy raises as an
    OperationalError: the class the API maps to a 503 with Retry-After."""
    short = create_engine(settings.database_url(test=True),
                          connect_args={"options": "-c statement_timeout=100"})
    try:
        with short.connect() as conn, pytest.raises(OperationalError, match="statement timeout"):
            conn.execute(text("SELECT pg_sleep(2)"))
    finally:
        short.dispose()
    app = create_app(settings.model_copy(update={"rate_limit_enabled": False}))

    @app.get("/api/v1/_cancelled")
    def cancelled() -> None:
        raise OperationalError("SELECT pg_sleep(2)", {}, Exception("canceling statement"))

    with TestClient(app) as client:
        _problem_503(client.get("/api/v1/_cancelled"), "DEPENDENCY_UNAVAILABLE",
                     settings.retry_after_seconds)


def test_every_503_carries_retry_after(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"rate_limit_enabled": False}))

    @app.get("/api/v1/_gateway_down")
    def gateway_down() -> None:
        raise DependencyUnavailableError("payout gateway did not respond; retry later")

    with TestClient(app) as client:
        _problem_503(client.get("/api/v1/_gateway_down"), "DEPENDENCY_UNAVAILABLE",
                     settings.retry_after_seconds)


# --- the rate limiter's store ------------------------------------------------------------------

class _DownStore:
    def hit(self, key: str, window_start: Any) -> int:
        raise OperationalError("INSERT INTO rate_limit_buckets", {}, Exception("server closed"))


def test_rate_limit_counters_unavailable_is_a_503_not_a_500(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"rate_limit_enabled": True,
                                                 "retry_after_seconds": 4}))
    app.state.rate_limiter.store = _DownStore()
    with TestClient(app) as client:
        _problem_503(client.get("/api/v1/auth/config"), "DEPENDENCY_UNAVAILABLE", 4)
