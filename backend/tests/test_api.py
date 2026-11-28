"""API skeleton: health, readiness, development tokens, identity, error shape."""

import datetime as dt
from collections.abc import Iterator

import factories as f
import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_permission
from app.core.clock import FrozenClock
from app.core.config import Settings
from app.core.security import Permission, Role, create_access_token
from app.main import create_app

PROBLEM = "application/problem+json"


def _token(client: TestClient, email: str) -> str:
    response = client.post("/api/v1/auth/dev-token", json={"email": email})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]  # type: ignore[no-any-return]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _assert_problem(response: object, status: int, code: str) -> dict[str, object]:
    assert response.status_code == status, response.text  # type: ignore[attr-defined]
    assert response.headers["content-type"] == PROBLEM  # type: ignore[attr-defined]
    body = response.json()  # type: ignore[attr-defined]
    assert body["status"] == status and body["code"] == code
    assert {"type", "title", "detail"} <= body.keys()
    return body  # type: ignore[no-any-return]


# --- health ------------------------------------------------------------------------------------

def test_healthz(client: TestClient) -> None:
    from app import __version__
    assert client.get("/healthz").json() == {"status": "ok", "version": __version__}


def test_readyz_when_migrated(client: TestClient) -> None:
    body = client.get("/readyz").json()
    assert body["status"] == "ready" and body["revision"] == "0007"


def test_readyz_reports_wrong_revision(owner_db: Session, settings: Settings) -> None:
    owner_db.execute(text("UPDATE alembic_version SET version_num = 'stale'"))
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: owner_db
    with TestClient(app) as c:
        body = _assert_problem(c.get("/readyz"), 503, "DEPENDENCY_UNAVAILABLE")
    assert body["current_revision"] == "stale" and body["expected_revision"] == "0007"


# --- dev token and /me -------------------------------------------------------------------------

def test_dev_token_and_me(client: TestClient) -> None:
    response = client.post("/api/v1/auth/dev-token",
                           json={"email": "Finance.Manager1@flowops.local"})  # case-insensitive
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer" and body["user"]["role"] == "finance_manager"

    me = client.get("/api/v1/me", headers=_auth(body["access_token"])).json()
    assert me["email"] == "finance.manager1@flowops.local"
    assert "refund.approve" in me["permissions"] and "policy.manage" not in me["permissions"]


def test_dev_token_unknown_and_inactive_users(client: TestClient) -> None:
    _assert_problem(client.post("/api/v1/auth/dev-token", json={"email": "nobody@x.local"}),
                    404, "NOT_FOUND")
    _assert_problem(client.post("/api/v1/auth/dev-token",
                                json={"email": "inactive.user@flowops.local"}), 404, "NOT_FOUND")


def test_dev_token_does_not_exist_in_prod(db: Session, settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"env": "prod"}))
    app.dependency_overrides[get_session] = lambda: db
    with TestClient(app) as c:
        _assert_problem(c.post("/api/v1/auth/dev-token", json={"email": "admin@flowops.local"}),
                        404, "NOT_FOUND")
        assert c.get("/docs").status_code == 404


def test_validation_error_shape(client: TestClient) -> None:
    response = client.post("/api/v1/auth/dev-token", json={"mail": "leaked-sentinel-77"})
    body = _assert_problem(response, 400, "VALIDATION_ERROR")
    assert body["errors"]
    assert "leaked-sentinel-77" not in str(body)   # rejected input is not echoed


# --- authentication failures -------------------------------------------------------------------

def test_missing_token(client: TestClient) -> None:
    response = client.get("/api/v1/me")
    _assert_problem(response, 401, "UNAUTHENTICATED")
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("token", ["garbage", "a.b.c", ""])
def test_invalid_token(client: TestClient, token: str) -> None:
    _assert_problem(client.get("/api/v1/me", headers=_auth(token)), 401, "UNAUTHENTICATED")


def test_expired_token(client: TestClient, db: Session, settings: Settings) -> None:
    user_id = f.user_id(db, "admin@flowops.local")
    past = FrozenClock(dt.datetime.now(dt.UTC) - dt.timedelta(days=2))
    token = create_access_token(user_id=user_id, email="admin@flowops.local", role=Role.ADMIN,
                                settings=settings, clock=past)
    _assert_problem(client.get("/api/v1/me", headers=_auth(token)), 401, "UNAUTHENTICATED")


def test_deactivated_user_is_rejected_immediately(client: TestClient, db: Session) -> None:
    token = _token(client, "support.agent2@flowops.local")
    assert client.get("/api/v1/me", headers=_auth(token)).status_code == 200
    db.execute(text("UPDATE users SET is_active = false "
                    "WHERE email = 'support.agent2@flowops.local'"))
    db.expire_all()
    _assert_problem(client.get("/api/v1/me", headers=_auth(token)), 401, "UNAUTHENTICATED")


def test_role_comes_from_database_not_token(client: TestClient, db: Session) -> None:
    token = _token(client, "sales.rep1@flowops.local")
    db.execute(text("UPDATE users SET role = 'sales_manager' "
                    "WHERE email = 'sales.rep1@flowops.local'"))
    db.expire_all()
    assert client.get("/api/v1/me", headers=_auth(token)).json()["role"] == "sales_manager"


# --- permission dependency and unexpected errors -----------------------------------------------

@pytest.fixture
def probe_client(db: Session, settings: Settings) -> Iterator[TestClient]:
    """App with two extra routes: one guarded by a permission, one that crashes."""
    app = create_app(settings)
    router = APIRouter()

    @router.get("/probe/audit", dependencies=[Depends(require_permission(Permission.AUDIT_READ))])
    def guarded() -> dict[str, str]:
        return {"ok": "yes"}

    @router.get("/probe/crash")
    def crash() -> None:
        raise RuntimeError("secret internal detail: password=hunter2")

    app.include_router(router)
    app.dependency_overrides[get_session] = lambda: db
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def test_require_permission(probe_client: TestClient) -> None:
    allowed = _token(probe_client, "finance.manager1@flowops.local")
    denied = _token(probe_client, "sales.rep1@flowops.local")
    assert probe_client.get("/probe/audit", headers=_auth(allowed)).json() == {"ok": "yes"}
    body = _assert_problem(probe_client.get("/probe/audit", headers=_auth(denied)),
                           403, "FORBIDDEN")
    assert "audit.read" in str(body["detail"])


def test_unhandled_error_hides_internals(probe_client: TestClient) -> None:
    response = probe_client.get("/probe/crash")
    _assert_problem(response, 500, "INTERNAL_ERROR")
    assert "hunter2" not in response.text and "RuntimeError" not in response.text


def test_unknown_route_is_problem_json(client: TestClient) -> None:
    _assert_problem(client.get("/api/v1/nope"), 404, "NOT_FOUND")
