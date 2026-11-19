"""The provider-neutral LLM layer: structured calls, adapters, cost, persistence."""

import json
import threading
from collections.abc import Iterator
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import factories as f
import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.llm import client_from_settings
from app.llm.base import (
    LlmProviderError,
    LlmRateLimited,
    LlmRefused,
    LlmRequest,
    LlmResponse,
    LlmTimeout,
    Message,
    Usage,
)
from app.llm.openai_compat import OpenAICompatibleClient
from app.llm.pricing import PRICES, Price, cost_usd
from app.llm.recorder import persist_calls
from app.llm.scripted import FaultInjectingClient, ScriptedClient
from app.llm.structured import Failure, call_structured, extract_json
from app.models import LlmCall, WorkflowRun
from app.models.enums import LlmCallStatus, LlmPurpose


class Out(BaseModel):
    model_config = ConfigDict(extra="forbid")
    colour: str
    count: int


REQ = LlmRequest(purpose=LlmPurpose.UNDERSTAND, prompt_version="test-v1",
                 messages=(Message("system", "rules"), Message("user", "data")),
                 json_schema=Out.model_json_schema())
NO_SLEEP: dict[str, Any] = {"sleep": lambda _s: None}


def test_valid_output_is_returned_and_recorded() -> None:
    r = call_structured(ScriptedClient([{"colour": "red", "count": 2}]), REQ, Out, **NO_SLEEP)
    assert r.ok and r.value == Out(colour="red", count=2) and not r.repaired
    assert [c.status for c in r.calls] == [LlmCallStatus.OK]
    assert r.calls[0].output_json == {"colour": "red", "count": 2}
    assert r.calls[0].prompt_version == "test-v1" and len(r.calls[0].request_hash) == 64


def test_invalid_output_gets_one_repair_with_the_errors() -> None:
    client = ScriptedClient([{"colour": "red"}, {"colour": "red", "count": 2}])
    r = call_structured(client, REQ, Out, **NO_SLEEP)
    assert r.ok and r.repaired
    assert [c.status for c in r.calls] == [LlmCallStatus.INVALID_OUTPUT, LlmCallStatus.OK]
    repair = client.requests[1].messages
    assert repair[-2].role == "assistant" and "count: Field required" in repair[-1].content


def test_second_invalid_output_fails_as_invalid() -> None:
    r = call_structured(ScriptedClient(["not json at all", {"colour": 1, "count": "x"}]),
                        REQ, Out, **NO_SLEEP)
    assert not r.ok and r.failure == Failure.INVALID
    assert len(r.calls) == 2 and all(c.output_json is None for c in r.calls)


def test_a_cut_off_reply_is_named_in_the_repair_and_not_echoed_in_full() -> None:
    """Third dev run: a 3B model looped on "1234567890" inside one argument until the token
    limit; the repair said only "output is not JSON", echoed the loop, and got it again."""
    loop = '{"colour": "' + "1234567890" * 60
    client = ScriptedClient([LlmResponse(text=loop, usage=Usage(10, 800), model="m",
                                         finish_reason="length"),
                             {"colour": "red", "count": 2}])
    r = call_structured(client, REQ, Out, **NO_SLEEP)
    assert r.ok and r.repaired
    assert "cut off at the 800-token limit" in (r.calls[0].error_detail or "")
    echoed, instruction = client.requests[1].messages[-2:]
    assert echoed.content.endswith("…[cut off]") and len(echoed.content) < 400
    assert "much shorter" in instruction.content


def test_an_ordinary_invalid_reply_is_echoed_whole() -> None:
    bad = {"colour": "red " * 50}
    client = ScriptedClient([bad, {"colour": "red", "count": 2}])
    call_structured(client, REQ, Out, **NO_SLEEP)
    assert client.requests[1].messages[-2].content == json.dumps(bad)
    assert "cut off" not in client.requests[1].messages[-1].content


def test_check_failures_count_as_invalid_output() -> None:
    client = ScriptedClient([{"colour": "red", "count": 99}, {"colour": "red", "count": 3}])
    r = call_structured(client, REQ, Out, check=lambda o: ["too many"] if o.count > 10 else [],
                        **NO_SLEEP)
    assert r.ok and r.value is not None and r.value.count == 3 and r.repaired


def test_timeouts_are_retried_then_succeed() -> None:
    sleeps: list[float] = []
    client = FaultInjectingClient(ScriptedClient([{"colour": "b", "count": 1}]),
                                  ["timeout", "rate_limited"])
    r = call_structured(client, REQ, Out, sleep=sleeps.append, max_retries=2)
    assert r.ok and len(sleeps) == 2
    assert [c.status for c in r.calls] == [LlmCallStatus.TIMEOUT, LlmCallStatus.RATE_LIMITED,
                                           LlmCallStatus.OK]


def test_retries_are_bounded() -> None:
    client = FaultInjectingClient(ScriptedClient(), ["timeout"] * 10)
    r = call_structured(client, REQ, Out, max_retries=2, **NO_SLEEP)
    assert r.failure == Failure.UNAVAILABLE and client.calls == 3


def test_permanent_errors_and_refusals_are_not_retried() -> None:
    r = call_structured(ScriptedClient([LlmProviderError("HTTP 400")]), REQ, Out, **NO_SLEEP)
    assert r.failure == Failure.UNAVAILABLE and len(r.calls) == 1
    r = call_structured(ScriptedClient([LlmRefused("no")]), REQ, Out, **NO_SLEEP)
    assert r.failure == Failure.INVALID and r.calls[0].status == LlmCallStatus.REFUSED


def test_no_provider_means_disabled_not_error() -> None:
    r = call_structured(None, REQ, Out)
    assert r.failure == Failure.DISABLED and r.calls == []


def test_errors_do_not_echo_model_input() -> None:
    r = call_structured(ScriptedClient([{"colour": "a@b.com", "count": "secret-value"}] * 2),
                        REQ, Out, **NO_SLEEP)
    assert all("secret-value" not in (c.error_detail or "") for c in r.calls)


@pytest.mark.parametrize("text", ['{"a": 1}', '```json\n{"a": 1}\n```', 'Sure! {"a": 1} Done.'])
def test_extract_json_tolerates_fences_and_prose(text: str) -> None:
    assert extract_json(text) == {"a": 1}


def test_cost_is_zero_for_local_and_unknown_flagged() -> None:
    usage = Usage(1000, 500)
    assert cost_usd("openai_compatible", "qwen2.5:3b", usage, local=True) == (Decimal(0), True)
    assert cost_usd("openai_compatible", "no-such-model", usage) == (Decimal(0), False)
    PRICES["priced-test-model"] = Price(Decimal("3"), Decimal("15"), Decimal("0.3"))
    try:
        cost, known = cost_usd("anthropic", "priced-test-model", Usage(1000, 500, 400))
        # (600 * 3 + 400 * 0.3 + 500 * 15) / 1e6
        assert known and cost == Decimal("0.009420")
    finally:
        del PRICES["priced-test-model"]


def test_calls_are_persisted_with_the_run(db: Session) -> None:
    run = f.make_run(db)
    db.flush()
    r = call_structured(FaultInjectingClient(ScriptedClient([{"colour": "x", "count": 1}]),
                                             ["timeout"]), REQ, Out, **NO_SLEEP)
    persist_calls(db, r.calls, run_id=run.id)
    rows = db.scalars(select(LlmCall).where(LlmCall.run_id == run.id)
                      .order_by(LlmCall.attempt)).all()
    assert [(x.attempt, x.status) for x in rows] == [(1, LlmCallStatus.TIMEOUT),
                                                     (2, LlmCallStatus.OK)]
    assert rows[1].output_json == {"colour": "x", "count": 1}
    assert db.get_one(WorkflowRun, run.id).llm_cost_usd == Decimal("0")


def test_settings_select_the_client() -> None:
    assert client_from_settings(Settings(llm_provider="none")) is None
    client = client_from_settings(Settings(llm_provider="openai_compatible",
                                           llm_base_url="http://localhost:11434/v1",
                                           llm_model="qwen2.5:3b"))
    assert isinstance(client, OpenAICompatibleClient)


# --- OpenAI-compatible adapter against a local fake server ----------------------------------


class _Fake(BaseHTTPRequestHandler):
    replies: ClassVar[list[tuple[int, Any]]] = []
    seen: ClassVar[list[dict[str, Any]]] = []

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Fake.seen.append({"path": self.path, "auth": self.headers.get("Authorization"),
                           "body": body})
        status, payload = _Fake.replies.pop(0)
        if status == -1:                       # simulate a hung server
            threading.Event().wait(payload)
            status, payload = 200, {}
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_args: Any) -> None:
        pass


@pytest.fixture
def fake_server() -> Iterator[str]:
    _Fake.replies, _Fake.seen = [], []
    server = HTTPServer(("127.0.0.1", 0), _Fake)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()
    server.server_close()


def _completion(content: str) -> dict[str, Any]:
    return {"model": "qwen2.5:3b", "choices": [{"message": {"content": content},
                                                "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30,
                      "prompt_tokens_details": {"cached_tokens": 100}}}


def test_adapter_sends_schema_and_parses_usage(fake_server: str) -> None:
    _Fake.replies = [(200, _completion('{"colour": "red", "count": 1}'))]
    client = OpenAICompatibleClient(base_url=fake_server, model="qwen2.5:3b", api_key="k")
    r = call_structured(client, REQ, Out, local_model=True, **NO_SLEEP)
    assert r.ok
    sent = _Fake.seen[0]
    assert sent["path"] == "/v1/chat/completions" and sent["auth"] == "Bearer k"
    assert sent["body"]["response_format"]["type"] == "json_schema"
    assert sent["body"]["temperature"] == 0.0
    assert r.calls[0].usage == Usage(120, 30, 100)


@pytest.mark.parametrize(("status", "error", "transient"), [
    (429, LlmRateLimited, True), (503, LlmProviderError, True), (400, LlmProviderError, False)])
def test_adapter_maps_http_errors(fake_server: str, status: int, error: type[Exception],
                                  transient: bool) -> None:
    _Fake.replies = [(status, {"error": "x"})]
    client = OpenAICompatibleClient(base_url=fake_server, model="m")
    with pytest.raises(error) as caught:
        client.complete(REQ)
    assert getattr(caught.value, "transient", None) is transient


def test_adapter_times_out(fake_server: str) -> None:
    _Fake.replies = [(-1, 1.0)]
    client = OpenAICompatibleClient(base_url=fake_server, model="m", timeout=0.2)
    with pytest.raises(LlmTimeout):
        client.complete(REQ)


def test_adapter_treats_empty_content_as_refusal(fake_server: str) -> None:
    _Fake.replies = [(200, _completion(""))]
    with pytest.raises(LlmRefused):
        OpenAICompatibleClient(base_url=fake_server, model="m").complete(REQ)


def test_unreachable_server_is_transient() -> None:
    client = OpenAICompatibleClient(base_url="http://127.0.0.1:9/v1", model="m", timeout=1)
    with pytest.raises(LlmProviderError) as caught:
        client.complete(REQ)
    assert caught.value.transient


# --- sent-schema helpers --------------------------------------------------------------------


def test_strip_keywords_keeps_fields_named_like_keywords() -> None:
    from app.llm.schema import strip_keywords

    schema = {"type": "object", "additionalProperties": False,
              "properties": {"pattern": {"type": "string", "pattern": r"^\d+$", "maxLength": 3},
                             "items": {"type": "array", "maxItems": 2,
                                       "items": {"type": "string", "minLength": 1}}}}
    out = strip_keywords(schema)
    assert set(out["properties"]) == {"pattern", "items"}
    assert out["properties"]["pattern"] == {"type": "string"}
    assert out["properties"]["items"] == {"type": "array", "items": {"type": "string"}}
    assert out["additionalProperties"] is False


def test_openai_compat_does_not_send_regex_patterns() -> None:
    client = OpenAICompatibleClient(base_url="http://x/v1", model="m")
    sent = json.dumps(client.build_body(LlmRequest(
        purpose=LlmPurpose.UNDERSTAND, prompt_version="v", messages=(Message("user", "x"),),
        json_schema={"type": "object", "properties": {"n": {"type": "string",
                                                            "pattern": r"^INV-\d+$"}}})))
    assert "pattern" not in sent and "\\\\d" not in sent
