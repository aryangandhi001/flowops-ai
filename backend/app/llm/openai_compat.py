"""OpenAI-compatible Chat Completions adapter (``POST {base_url}/chat/completions``).

One adapter covers every server that speaks this dialect: Ollama (``http://localhost:11434/v1``),
llama.cpp's server, vLLM, LM Studio, OpenAI itself and Gemini's compatible endpoint. That is why
the project's default open-model path (D3: a small quantized model in Ollama) needs no SDK.

It is written on the standard library (``urllib``) on purpose: one POST does not justify a new
dependency, and the error mapping below is easier to see without a client library in between.

``response_format`` controls how strongly the server is asked for JSON:

* ``json_schema``: constrained decoding against the schema, where the server supports it;
* ``json_object``: "valid JSON", no schema (older servers);
* ``none``: plain text; the prompt asks for JSON and validation does the rest.

Whatever the server promises, the output is still validated by :mod:`app.llm.structured`.
"""

import json
import urllib.error
import urllib.request
from typing import Any, Literal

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

ResponseFormat = Literal["json_schema", "json_object", "none"]


class OpenAICompatibleClient:
    provider = "openai_compatible"

    def __init__(self, *, base_url: str, model: str, api_key: str = "", timeout: float = 30.0,
                 response_format: ResponseFormat = "json_schema") -> None:
        if not base_url or not model:
            raise ValueError("openai_compatible needs FLOWOPS_LLM_BASE_URL and FLOWOPS_LLM_MODEL")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key
        self.timeout = timeout
        self.response_format = response_format

    def build_body(self, request: LlmRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
        }
        if request.json_schema is not None and self.response_format == "json_schema":
            # Constraint keywords are dropped from what is sent (llama.cpp-based servers fail on
            # regex escapes like \\d); app.llm.structured still validates them client-side.
            body["response_format"] = {"type": "json_schema", "json_schema": {
                "name": request.schema_name, "schema": strip_keywords(request.json_schema)}}
        elif request.json_schema is not None and self.response_format == "json_object":
            body["response_format"] = {"type": "json_object"}
        return body

    def complete(self, request: LlmRequest) -> LlmResponse:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        http_request = urllib.request.Request(
            f"{self.base_url}/chat/completions", method="POST", headers=headers,
            data=json.dumps(self.build_body(request)).encode())
        try:
            # B310 (file: and custom schemes): Settings accepts only http(s), _only_web_addresses
            with urllib.request.urlopen(http_request, timeout=self.timeout) as response:  # nosec B310
                payload = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise LlmRateLimited(f"HTTP 429 from {self.base_url}") from exc
            # 5xx: the server may recover; 4xx: our request is wrong and will stay wrong.
            raise LlmProviderError(f"HTTP {exc.code} from {self.base_url}",
                                   transient=exc.code >= 500) from exc
        except TimeoutError as exc:      # socket.timeout is an alias since 3.10
            raise LlmTimeout(f"no response within {self.timeout}s") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise LlmTimeout(f"no response within {self.timeout}s") from exc
            raise LlmProviderError(f"cannot reach {self.base_url}: {exc.reason}",
                                   transient=True) from exc
        except json.JSONDecodeError as exc:
            raise LlmProviderError("server returned a non-JSON body", transient=True) from exc
        return parse_response(payload, self.model)


def parse_response(payload: dict[str, Any], default_model: str) -> LlmResponse:
    try:
        choice = payload["choices"][0]
        message = choice["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LlmProviderError("response has no choices[0].message") from exc
    if message.get("refusal"):
        raise LlmRefused(str(message["refusal"])[:200])
    text = message.get("content") or ""
    if not text.strip():
        raise LlmRefused(f"empty content (finish_reason={choice.get('finish_reason')})")
    usage = payload.get("usage") or {}
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    return LlmResponse(
        text=text, model=payload.get("model") or default_model,
        finish_reason=choice.get("finish_reason"),
        usage=Usage(input_tokens=int(usage.get("prompt_tokens") or 0),
                    output_tokens=int(usage.get("completion_tokens") or 0),
                    cache_read_tokens=int(cached)))
