"""Anthropic adapter: the real SDK against a local fake server (no network, no cost)."""

import json
import threading
from collections.abc import Iterator
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import pytest
from pydantic import BaseModel, ConfigDict, Field

pytest.importorskip("anthropic")

from app.llm.anthropic_adapter import FALLBACK_BETA, AnthropicClient, api_schema
from app.llm.base import (
    LlmProviderError,
    LlmRateLimited,
    LlmRefused,
    LlmRequest,
    LlmTimeout,
    Message,
    Usage,
)
from app.llm.structured import call_structured
from app.models.enums import LlmPurpose


class Out(BaseModel):
    model_config = ConfigDict(extra="forbid")
    colour: str = Field(max_length=10)
    count: int = Field(ge=0, le=5)


REQ = LlmRequest(purpose=LlmPurpose.UNDERSTAND, prompt_version="t-v1",
                 messages=(Message("system", "rules"), Message("user", "data")),
                 json_schema=Out.model_json_schema())


class _Fake(BaseHTTPRequestHandler):
    replies: ClassVar[list[tuple[int, Any]]] = []
    seen: ClassVar[list[dict[str, Any]]] = []

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Fake.seen.append({"path": self.path, "beta": self.headers.get("anthropic-beta"),
                           "body": body})
        status, payload = _Fake.replies.pop(0)
        if status == -1:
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
def base_url() -> Iterator[str]:
    _Fake.replies, _Fake.seen = [], []
    server = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def _message(text: str, stop: str = "end_turn", **extra: Any) -> dict[str, Any]:
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": text}], "stop_reason": stop,
            "stop_sequence": None,
            "usage": {"input_tokens": 200, "output_tokens": 40, "cache_read_input_tokens": 800,
                      "cache_creation_input_tokens": 0}, **extra}


def _client(base_url: str, **kw: Any) -> AnthropicClient:
    return AnthropicClient(api_key="test-key", base_url=base_url, timeout=kw.pop("timeout", 5),
                           **kw)


def test_unsupported_schema_keywords_are_stripped() -> None:
    schema = api_schema(Out.model_json_schema())
    text = json.dumps(schema)
    assert "maxLength" not in text and "maximum" not in text and "minimum" not in text
    assert schema["additionalProperties"] is False


def test_request_shape(base_url: str) -> None:
    _Fake.replies = [(200, _message('{"colour": "red", "count": 2}'))]
    out = _client(base_url).complete(REQ)
    sent = _Fake.seen[0]
    body = sent["body"]
    assert sent["path"].startswith("/v1/messages")
    assert body["model"] == "claude-opus-5-5" and body["system"] == "rules"
    assert body["messages"] == [{"role": "user", "content": "data"}]
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "temperature" not in body and body["max_tokens"] >= 8000
    assert body["fallbacks"] == "default" and FALLBACK_BETA in (sent["beta"] or "")
    # Anthropic reports uncached and cached input separately; Usage.input_tokens is the total
    assert out.usage == Usage(input_tokens=1000, output_tokens=40, cache_read_tokens=800)


def test_validated_end_to_end_with_cost(base_url: str) -> None:
    _Fake.replies = [(200, _message('{"colour": "red", "count": 9}')),       # breaks le=5
                     (200, _message('{"colour": "red", "count": 3}'))]
    r = call_structured(_client(base_url), REQ, Out, sleep=lambda _s: None)
    assert r.ok and r.repaired and r.value is not None and r.value.count == 3
    # per call: (200 uncached * 4 + 800 cached * 0.20 + 40 out * 20) / 1e6 = 0.001760
    assert r.calls[1].cost_usd == Decimal("0.001760")
    repair_turn = _Fake.seen[1]["body"]["messages"]
    assert [m["role"] for m in repair_turn] == ["user", "assistant", "user"]   # no prefill


def test_refusal_raises(base_url: str) -> None:
    _Fake.replies = [(200, _message("", stop="refusal",
                                    stop_details={"type": "refusal", "category": "cyber",
                                                  "explanation": None}))]
    with pytest.raises(LlmRefused, match="cyber"):
        _client(base_url).complete(REQ)


@pytest.mark.parametrize(("status", "error", "transient"), [
    (429, LlmRateLimited, True), (529, LlmProviderError, True), (500, LlmProviderError, True),
    (400, LlmProviderError, False)])
def test_http_errors_are_mapped(base_url: str, status: int, error: type[Exception],
                                transient: bool) -> None:
    _Fake.replies = [(status, {"type": "error", "error": {"type": "x", "message": "m"}})]
    with pytest.raises(error) as caught:
        _client(base_url).complete(REQ)
    assert getattr(caught.value, "transient", None) is transient
    assert len(_Fake.seen) == 1                       # the SDK's own retries are off


def test_timeout_is_mapped(base_url: str) -> None:
    _Fake.replies = [(-1, 2.0)]
    with pytest.raises(LlmTimeout):
        _client(base_url, timeout=0.3).complete(REQ)


def test_fallbacks_can_be_turned_off(base_url: str) -> None:
    _Fake.replies = [(200, _message('{"colour": "a", "count": 1}'))]
    _client(base_url, fallbacks=False).complete(REQ)
    assert "fallbacks" not in _Fake.seen[0]["body"]
