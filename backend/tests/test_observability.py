"""Phase 7 observability: JSON log lines with request_id / run_id / tool, a structured access log,
redaction on every path, and ``GET /api/v1/metrics/summary``."""

import io
import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock, SystemClock
from app.core.config import get_settings
from app.core.security import create_access_token
from app.models import User
from app.models.enums import RunChannel, SystemConfig
from app.observability.logging import configure_logging, get_logger
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor
from app.workflows.runs import RunRecorder


class Lines:
    def __init__(self) -> None:
        self.buffer = io.StringIO()

    def all(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.buffer.getvalue().splitlines() if line.strip()]

    def events(self, name: str) -> list[dict[str, Any]]:
        return [line for line in self.all() if line.get("event") == name]


@pytest.fixture
def logs() -> Iterator[Lines]:
    """Capture JSON lines (configured after any app was created, since create_app configures)."""
    lines = Lines()
    configure_logging(stream=lines.buffer)
    yield lines
    configure_logging()


def _auth(db: Session, email: str) -> dict[str, str]:
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    token = create_access_token(user_id=user.id, email=user.email, role=user.role,
                                settings=get_settings(), clock=SystemClock())
    return {"Authorization": f"Bearer {token}"}


# --- request context and access log -------------------------------------------------------------

def test_each_request_is_logged_once_with_its_request_id(client: TestClient, logs: Lines) -> None:
    response = client.get("/healthz", headers={"X-Request-ID": "req-abc_123"})
    assert response.status_code == 200 and response.headers["X-Request-ID"] == "req-abc_123"
    [line] = logs.events("http_request")
    assert line["request_id"] == "req-abc_123" and line["path"] == "/healthz"
    assert line["status"] == 200 and line["method"] == "GET" and line["duration_ms"] >= 0
    assert line["level"] == "info" and "timestamp" in line


@pytest.mark.parametrize("offered", ["has spaces", "x" * 65, "evil\r\nSet-Cookie: a=b", ""])
def test_a_malformed_request_id_is_replaced(client: TestClient, logs: Lines, offered: str) -> None:
    headers = {"X-Request-ID": offered} if "\n" not in offered else {}
    response = client.get("/healthz", headers=headers)
    issued = response.headers["X-Request-ID"]
    assert issued != offered and len(issued) == 32
    assert logs.events("http_request")[0]["request_id"] == issued


def test_the_query_string_never_reaches_the_log(client: TestClient, logs: Lines) -> None:
    client.get("/healthz?email=priya.sharma@abctech.example&token=secret123")
    text = logs.buffer.getvalue()
    assert "priya.sharma" not in text and "secret123" not in text
    assert logs.events("http_request")[0]["path"] == "/healthz"


def test_context_does_not_leak_between_requests(client: TestClient, logs: Lines) -> None:
    client.get("/healthz", headers={"X-Request-ID": "first"})
    client.get("/healthz")
    first, second = logs.events("http_request")
    assert first["request_id"] == "first" and second["request_id"] != "first"
    assert "run_id" not in second


# --- run and tool context -----------------------------------------------------------------------

def test_tool_lines_carry_the_run_and_the_tool(db: Session, logs: Lines) -> None:
    actor = db.scalar(select(User).where(User.email == "support.agent1@flowops.local"))
    assert actor is not None
    clock = FrozenClock(SystemClock().now())
    rec = RunRecorder.create(db, actor=actor, text="t", config=SystemConfig.DIRECT,
                             channel=RunChannel.API, clock=clock)
    full = ToolExecutor(default_registry(), clock=clock)
    reduced = ToolExecutor(default_registry(), clock=clock, reduced=True)
    policies = load_active_policies(db)
    credit = {"invoice_number": "INV-1002", "amount": "999999.00", "reason_code": "goodwill"}
    assert not full.execute(db, tool="issue_credit_note", args=credit, actor=actor,
                            run_id=rec.run.id, policies=policies).succeeded     # policy stage
    assert not reduced.execute(db, tool="issue_credit_note", args=credit, actor=actor,
                               run_id=rec.run.id, policies=policies).succeeded  # in the handler
    [blocked] = logs.events("tool_blocked")
    [failed] = logs.events("tool_failed")
    assert (blocked["status"], blocked["code"]) == ("policy_denied", "POLICY_DENIED")
    assert failed["code"] == "VALIDATION_ERROR"
    for line in (blocked, failed):
        assert line["run_id"] == str(rec.run.id) and line["tool"] == "issue_credit_note"


def test_standard_library_lines_are_json_and_redacted(logs: Lines) -> None:
    logging.getLogger("some.library").warning("contact %s now", "anita.desai@bharatretail.example")
    [line] = [x for x in logs.all() if x.get("logger") == "some.library"]
    assert line["level"] == "warning" and "anita.desai" not in json.dumps(line)


def test_structlog_lines_are_redacted_under_any_key(logs: Lines) -> None:
    get_logger("t").info("lookup", note="ask priya.sharma@abctech.example",
                         authorization="Bearer abc.def.ghi")
    [line] = logs.events("lookup")
    assert "priya.sharma" not in json.dumps(line) and line["authorization"] == "[REDACTED]"


def test_phone_numbers_in_log_text_are_masked_and_record_numbers_are_not(logs: Lines) -> None:
    get_logger("t").info("lookup", note="caller +91 98765 43210 about ORD-1005",
                         run_id="3f2b8c1a-1234-4abc-9def-987654321012")
    [line] = logs.events("lookup")
    assert line["note"] == "caller [REDACTED] about ORD-1005"
    assert line["run_id"] == "3f2b8c1a-1234-4abc-9def-987654321012"
    assert line["timestamp"].startswith("20")


# --- /metrics/summary ---------------------------------------------------------------------------

def test_metrics_summary_counts_what_happened(client: TestClient, db: Session) -> None:
    agent = _auth(db, "support.agent1@flowops.local")
    refused = client.post("/api/v1/finance/refunds", headers=agent, json={
        "invoice_number": "INV-1003", "amount": "1000", "reason_code": "damaged_item"})
    assert refused.status_code == 422, refused.text          # outside the return window
    response = client.get("/api/v1/metrics/summary",
                          headers=_auth(db, "finance.manager1@flowops.local"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) >= {"generated_at", "runs", "tool_executions", "approvals",
                         "escalations_open", "outbox", "llm_calls"}
    assert {"status": "policy_denied", "error_code": "POLICY_DENIED"}.items() <= next(
        r for r in body["tool_executions"] if r["status"] == "policy_denied").items()
    assert any(r["system_config"] == "direct" for r in body["runs"])
    assert set(body["llm_calls"]) >= {"count", "latency_ms_p50", "latency_ms_p95", "cost_usd"}


def test_metrics_summary_is_for_auditors_only(client: TestClient, db: Session) -> None:
    response = client.get("/api/v1/metrics/summary",
                          headers=_auth(db, "support.agent1@flowops.local"))
    assert response.status_code == 403
    assert client.get("/api/v1/metrics/summary").status_code == 401


@pytest.mark.parametrize(("raw", "masked"), [
    ("GET /x?token=abc123&page=2", "GET /x?token=[REDACTED]&page=2"),
    ("api_key=sk-live-9 used", "api_key=[REDACTED] used"),
    ("Password=hunter2", "Password=[REDACTED]"),
    ("page=2&sort=asc", "page=2&sort=asc"),
])
def test_key_value_secrets_inside_a_string_are_masked(raw: str, masked: str) -> None:
    from app.observability.logging import redact
    assert redact(raw) == masked
