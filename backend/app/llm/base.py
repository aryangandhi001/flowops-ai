"""The provider-neutral LLM contract (docs/architecture/01-architecture.md §5.1).

Everything above this module (structured calls, agent tasks, the graph) talks to an
:class:`LlmClient`; nothing above it knows which vendor or server answered. Adapters translate
one :class:`LlmRequest` into one provider call and return one :class:`LlmResponse`, or raise one
of the typed errors below. Adapters do not retry, repair or validate: that policy lives in
:mod:`app.llm.structured`, once, for every provider.
"""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from app.models.enums import LlmPurpose

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True)
class LlmRequest:
    purpose: LlmPurpose
    prompt_version: str
    messages: tuple[Message, ...]
    json_schema: dict[str, Any] | None = None     # sent to providers that support it
    schema_name: str = "output"
    max_output_tokens: int = 800
    temperature: float = 0.0                       # extraction and choice, not creativity

    def with_messages(self, *extra: Message) -> "LlmRequest":
        return LlmRequest(self.purpose, self.prompt_version, self.messages + extra,
                          self.json_schema, self.schema_name, self.max_output_tokens,
                          self.temperature)


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0


@dataclass(frozen=True)
class LlmResponse:
    text: str
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    finish_reason: str | None = None


class LlmClient(Protocol):
    provider: str
    model: str

    def complete(self, request: LlmRequest) -> LlmResponse: ...


# --- errors ---------------------------------------------------------------------------------


class LlmError(Exception):
    """Base class. ``transient`` errors may succeed if the same call is repeated."""

    transient = False


class LlmTimeout(LlmError):
    transient = True


class LlmRateLimited(LlmError):
    transient = True


class LlmProviderError(LlmError):
    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


class LlmRefused(LlmError):
    """The model declined to answer (safety refusal or empty content)."""
