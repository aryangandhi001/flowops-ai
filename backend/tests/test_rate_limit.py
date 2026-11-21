"""Rate limiting: per IP on login, per user on writes and runs, 429 + Retry-After (owner decision
2026-11-21). The suite runs with limits off (conftest); these tests switch them on."""

import datetime as dt
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.api.deps import get_session, get_unit_session
from app.api.ratelimit import Limit, MemoryStore, PostgresStore, RateLimiter
from app.core.clock import SystemClock
from app.core.config import Settings
from app.core.security import Role, create_access_token
from app.main import create_app


class Clock:
    def __init__(self) -> None:
        self.t = dt.datetime(2026, 11, 22, 1, 0, 10, tzinfo=dt.UTC)

    def __call__(self) -> dt.datetime:
        return self.t


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def limited(db: Session, settings: Settings, clock: Clock) -> Iterator[TestClient]:
    small = settings.model_copy(update={
        "rate_limit_enabled": True, "rate_limit_login_per_minute": 3,
        "rate_limit_writes_per_minute": 2, "rate_limit_runs_per_minute": 1,
        "rate_limit_reads_per_minute": 5})
    app = create_app(small)
    limiter: RateLimiter = app.state.rate_limiter
    limiter.store, limiter.now = MemoryStore(), clock      # same object the middleware uses
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_unit_session] = lambda: db
    with TestClient(app) as c:
        yield c


def _token(settings: Settings, user_id: int) -> dict[str, str]:
    token = create_access_token(user_id=user_id, email="x@test.local", role=Role.SUPPORT_AGENT,
                                settings=settings, clock=SystemClock())
    return {"Authorization": f"Bearer {token}"}


def _login(c: TestClient) -> object:
    return c.post("/api/v1/auth/login", json={"email": "a@b.example", "password": "nope nope"})


def test_login_is_limited_per_ip_with_retry_after(limited: TestClient, clock: Clock) -> None:
    assert [_login(limited).status_code for _ in range(3)] == [401, 401, 401]  # type: ignore[attr-defined]
    blocked = _login(limited)
    assert blocked.status_code == 429  # type: ignore[attr-defined]
    assert blocked.headers["content-type"] == "application/problem+json"  # type: ignore[attr-defined]
    assert blocked.json()["code"] == "RATE_LIMITED"  # type: ignore[attr-defined]
    assert blocked.headers["Retry-After"] == "50"   # window 01:00:00-01:01:00, now 01:00:10  # type: ignore[attr-defined]
    clock.t += dt.timedelta(seconds=50)              # next window
    assert _login(limited).status_code == 401  # type: ignore[attr-defined]


def test_writes_are_limited_per_user_not_globally(limited: TestClient, settings: Settings,
                                                  db: Session) -> None:
    from sqlalchemy import select

    from app.models import User
    a, b = db.scalars(select(User.id).where(User.role == Role.SUPPORT_AGENT).limit(2)).all()
    body = {"channel": "portal", "subject": "Printer jams", "description": "jams daily"}
    codes_a = [limited.post("/api/v1/support/tickets", json=body, headers=_token(settings, a))
               .status_code for _ in range(3)]
    assert codes_a[:2] != [429, 429] and codes_a[2] == 429
    assert limited.post("/api/v1/support/tickets", json=body,
                        headers=_token(settings, b)).status_code != 429


def test_runs_have_their_own_tighter_budget(limited: TestClient, settings: Settings,
                                            db: Session) -> None:
    from sqlalchemy import select

    from app.models import User
    uid = db.scalar(select(User.id).where(User.email == "support.agent1@flowops.local"))
    assert uid is not None
    h = _token(settings, uid)
    assert limited.post("/api/v1/workflow-runs", json={"request_text": "hi"},
                        headers=h).status_code != 429
    assert limited.post("/api/v1/workflow-runs", json={"request_text": "hi"},
                        headers=h).status_code == 429


def test_forged_tokens_count_against_the_ip(limited: TestClient) -> None:
    for i in range(5):
        assert limited.get("/api/v1/me", headers={"Authorization": f"Bearer forged{i}"}
                           ).status_code == 401
    assert limited.get("/api/v1/me", headers={"Authorization": "Bearer forged9"}
                       ).status_code == 429


def test_health_probes_are_never_limited(limited: TestClient) -> None:
    assert all(limited.get("/healthz").status_code == 200 for _ in range(20))


def test_limits_are_off_when_disabled(client: TestClient) -> None:
    assert not hasattr(client.app.state, "rate_limiter")  # type: ignore[attr-defined]


@pytest.mark.parametrize(("method", "path", "name"), [
    ("POST", "/api/v1/auth/login", "login"), ("POST", "/api/v1/workflow-runs", "runs"),
    ("POST", "/api/v1/support/tickets", "write"), ("PATCH", "/api/v1/admin/users/2", "write"),
    ("GET", "/api/v1/orders", "read"), ("GET", "/healthz", None), ("GET", "/readyz", None),
    ("GET", "/docs", None)])
def test_classification(settings: Settings, method: str, path: str, name: str | None) -> None:
    limit = RateLimiter(MemoryStore(), settings).classify(method, path)
    assert (limit.name if limit else None) == name


def test_memory_store_resets_each_window() -> None:
    store, w1, w2 = MemoryStore(), dt.datetime(2026, 1, 1, tzinfo=dt.UTC), \
        dt.datetime(2026, 1, 1, 0, 1, tzinfo=dt.UTC)
    assert [store.hit("k", w1) for _ in range(3)] == [1, 2, 3]
    assert store.hit("k", w2) == 1 and store.hit("other", w2) == 1


def test_postgres_store_counts_across_connections_and_windows(app_engine: Engine,
                                                              owner_engine: Engine) -> None:
    store, key = PostgresStore(app_engine), f"test:{uuid.uuid4().hex}"
    w1 = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    try:
        assert [store.hit(key, w1) for _ in range(3)] == [1, 2, 3]
        assert PostgresStore(app_engine).hit(key, w1) == 4       # shared, not per process
        assert store.hit(key, w1 + dt.timedelta(minutes=1)) == 1
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM rate_limit_buckets WHERE key = :k"), {"k": key})


def test_limit_window_maths(settings: Settings) -> None:
    now = dt.datetime(2026, 11, 22, 1, 0, 59, 500000, tzinfo=dt.UTC)
    limiter = RateLimiter(MemoryStore(), settings, now=lambda: now)
    decision = limiter.check("k", Limit("write", 1))
    assert decision.allowed and decision.retry_after == 1        # never 0
    assert not limiter.check("k", Limit("write", 1)).allowed
