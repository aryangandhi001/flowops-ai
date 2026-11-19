"""Deterministic adapters for tests and benchmark replay.

:class:`ScriptedClient` answers from a script instead of a model, so every LLM code path (valid
output, invalid output, repair, timeout, refusal) can be tested exactly and repeatably.
:class:`FaultInjectingClient` wraps any client and injects failures on chosen calls, which is how
the reliability tests and the benchmark's fault scenarios exercise retry and fallback.
"""

import json
from collections import deque
from collections.abc import Callable, Iterable
from typing import Any, Literal

from app.llm.base import (
    LlmClient,
    LlmError,
    LlmProviderError,
    LlmRateLimited,
    LlmRefused,
    LlmRequest,
    LlmResponse,
    LlmTimeout,
    Usage,
)

# A script step is a reply (dict → JSON, str → raw text), a full LlmResponse (e.g. to set its
# finish_reason), an exception to raise, or a function of the request returning a reply.
Step = (dict[str, Any] | str | LlmResponse | LlmError
        | Callable[[LlmRequest], "dict[str, Any] | str"])


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)          # rough rule of thumb; only for plausible usage numbers


class ScriptedClient:
    provider = "scripted"

    def __init__(self, steps: Iterable[Step] = (), *, model: str = "scripted-v1") -> None:
        self.model = model
        self._steps: deque[Step] = deque(steps)
        self.requests: list[LlmRequest] = []

    def push(self, *steps: Step) -> None:
        self._steps.extend(steps)

    @property
    def remaining(self) -> int:
        return len(self._steps)

    def complete(self, request: LlmRequest) -> LlmResponse:
        self.requests.append(request)
        if not self._steps:
            raise AssertionError(f"ScriptedClient: no scripted reply for call "
                                 f"#{len(self.requests)} ({request.purpose})")
        step = self._steps.popleft()
        if isinstance(step, LlmError):
            raise step
        if isinstance(step, LlmResponse):
            return step
        if callable(step):
            step = step(request)
        text = step if isinstance(step, str) else json.dumps(step)
        prompt = sum(_approx_tokens(m.content) for m in request.messages)
        return LlmResponse(text=text, usage=Usage(prompt, _approx_tokens(text)), model=self.model,
                           finish_reason="stop")


Fault = Literal["timeout", "rate_limited", "provider_error", "refused", "garbage", "ok"]


class FaultInjectingClient:
    """Injects ``faults[i]`` on the i-th call; ``"ok"`` or running past the list passes through."""

    def __init__(self, inner: LlmClient, faults: Iterable[Fault]) -> None:
        self.inner = inner
        self.provider = inner.provider
        self.model = inner.model
        self._faults = list(faults)
        self.calls = 0

    def complete(self, request: LlmRequest) -> LlmResponse:
        fault = self._faults[self.calls] if self.calls < len(self._faults) else "ok"
        self.calls += 1
        match fault:
            case "timeout":
                raise LlmTimeout("injected timeout")
            case "rate_limited":
                raise LlmRateLimited("injected 429")
            case "provider_error":
                raise LlmProviderError("injected 503", transient=True)
            case "refused":
                raise LlmRefused("injected refusal")
            case "garbage":
                return LlmResponse(text="I think the answer is probably a refund?",
                                   model=self.model)
            case _:
                return self.inner.complete(request)
