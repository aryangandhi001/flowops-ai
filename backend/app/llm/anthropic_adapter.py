"""Anthropic Messages API adapter (official ``anthropic`` SDK, optional extra).

Install with ``uv sync --extra anthropic``. This is the optional paid-API comparison path of
decision D3; the default development path is a local open model through
:mod:`app.llm.openai_compat`.

Request shape and why:

* ``system`` messages go to the top-level ``system`` parameter; the rest stay in order. The
  repair turn (assistant output + user correction) ends with a user message, so there is never an
  assistant prefill (rejected by current models).
* **Native structured outputs** (``output_config.format`` with a JSON Schema). The API does not
  accept string-length, array-length and numeric-range keywords, so they are stripped from the
  schema sent and enforced client-side by :mod:`app.llm.structured`, which validates every
  provider's output against the full Pydantic model anyway.
* ``output_config.effort`` defaults to ``low``: these are narrow extraction and choice tasks.
  No ``temperature``: current Claude models reject sampling parameters.
* **Refusal fallbacks** are enabled (``fallbacks="default"`` with the
  ``server-side-fallback-2026-07-01`` beta): on a safety decline the API re-runs the request on
  a fallback model inside the same call. If the whole chain refuses, ``stop_reason`` is
  ``refusal`` and :class:`~app.llm.base.LlmRefused` is raised.
* The SDK's own retries are turned off (``max_retries=0``) so that the retry policy lives in one
  place, :mod:`app.llm.structured`, for every provider.
"""

from typing import Any

from app.llm.base import (
    LlmProviderError,
    LlmRateLimited,
    LlmRefused,
    LlmRequest,
    LlmResponse,
    LlmTimeout,
    Usage,
)
from app.llm.schema import strip_keywords

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
def api_schema(schema: Any) -> Any:
    """Copy of ``schema`` without the keywords structured outputs does not accept."""
    return strip_keywords(schema)


class AnthropicClient:
    provider = "anthropic"

    def __init__(self, *, model: str = "", api_key: str = "", timeout: float = 60.0,
                 effort: str = "low", base_url: str | None = None,
                 fallbacks: bool = True) -> None:
        try:
            import anthropic
        except ImportError as exc:                       # pragma: no cover - depends on extras
            raise RuntimeError("the anthropic extra is not installed: "
                               "uv sync --extra anthropic") from exc
        self._anthropic = anthropic
        self.model = model or DEFAULT_MODEL
        self.effort = effort
        self.fallbacks = fallbacks
        # api_key=None lets the SDK resolve ANTHROPIC_API_KEY / an `ant auth login` profile.
        self._client = anthropic.Anthropic(api_key=api_key or None, base_url=base_url,
                                           timeout=timeout, max_retries=0)

    def build_params(self, request: LlmRequest) -> dict[str, Any]:
        system = "\n\n".join(m.content for m in request.messages if m.role == "system")
        output_config: dict[str, Any] = {"effort": self.effort}
        if request.json_schema is not None:
            output_config["format"] = {"type": "json_schema",
                                       "schema": api_schema(request.json_schema)}
        params: dict[str, Any] = {
            "model": self.model,
            # Thinking is always on for current models and counts against max_tokens; a tight cap
            # would truncate the JSON. Only generated tokens are billed, so headroom is free.
            "max_tokens": max(request.max_output_tokens, 8000),
            "messages": [{"role": m.role, "content": m.content}
                         for m in request.messages if m.role != "system"],
            "output_config": output_config,
        }
        if system:
            params["system"] = system
        if self.fallbacks:
            params["betas"] = [FALLBACK_BETA]
            params["fallbacks"] = "default"
        return params

    def complete(self, request: LlmRequest) -> LlmResponse:
        a = self._anthropic
        try:
            message = self._client.beta.messages.create(**self.build_params(request))
        except a.APITimeoutError as exc:                 # subclass of APIConnectionError
            raise LlmTimeout(str(exc)) from exc
        except a.RateLimitError as exc:
            raise LlmRateLimited(f"HTTP 429: {exc.message}") from exc
        except a.APIStatusError as exc:
            raise LlmProviderError(f"HTTP {exc.status_code}: {exc.message}",
                                   transient=exc.status_code >= 500) from exc
        except a.APIConnectionError as exc:
            raise LlmProviderError(f"connection error: {exc}", transient=True) from exc

        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            raise LlmRefused(f"refusal (category={category})")
        text = "".join(b.text for b in message.content if b.type == "text")
        if not text.strip():
            raise LlmRefused(f"no text content (stop_reason={message.stop_reason})")
        usage = message.usage
        return LlmResponse(
            text=text, model=message.model, finish_reason=message.stop_reason,
            usage=Usage(input_tokens=(usage.input_tokens or 0)
                        + (usage.cache_read_input_tokens or 0),
                        output_tokens=usage.output_tokens or 0,
                        cache_read_tokens=usage.cache_read_input_tokens or 0))
