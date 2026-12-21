"""Structured calls: the one place that decides what to do with model output.

Three things are easy to confuse (``08`` Phase 4 "explain-it"):

* **JSON mode** promises syntactically valid JSON, nothing about its shape;
* **schema-constrained decoding** makes the server sample only tokens that fit a JSON Schema, so
  the shape is right, but not the *meaning* (a choice id can still be one we never offered);
* a **validated** response is one *our* code has parsed into a Pydantic model and checked against
  the request's facts (``check``). Only validated output is ever returned from here.

Policy, identical for every provider (``03`` §2.2, ``01`` §5.1):

1. Transient errors (timeout, 429, 5xx, unreachable): retry up to ``max_retries`` times with
   full-jitter exponential backoff. Exhausted → failure ``llm_unavailable``.
2. Output that is not JSON, does not fit the schema, or fails ``check``: **one** repair attempt
   with the error list fed back. Still invalid → failure ``llm_output_invalid``.
3. Refusals and permanent errors: no retry → ``llm_output_invalid`` / ``llm_unavailable``.

Every provider call becomes one :class:`CallRecord` (an ``llm_calls`` row), including failed
ones, so cost and reliability evidence is complete. Raw prompts and raw outputs are not
recorded (they may contain personal data); validated output and errors are stored with personal
identifiers removed (:func:`app.core.pii.scrub`).
"""

import json
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.canonical import sha256_hex, to_jsonable
from app.core.pii import scrub
from app.llm.base import (
    LlmClient,
    LlmError,
    LlmProviderError,
    LlmRateLimited,
    LlmRefused,
    LlmRequest,
    LlmTimeout,
    Message,
    Usage,
)
from app.llm.pricing import cost_usd
from app.models.enums import LlmCallStatus, LlmPurpose
from app.observability.logging import redact

MAX_REPAIRS = 1
BACKOFF_BASE_SECONDS = 0.5
MAX_ERROR_CHARS = 1000
CUT_OFF_ECHO_CHARS = 300                   # how much of a cut-off reply a repair shows back
CUT_OFF_REASONS = frozenset({"length", "max_tokens"})   # OpenAI-style and Anthropic stop reasons


class Failure(StrEnum):
    DISABLED = "llm_disabled"             # LLM_PROVIDER=none: not an error, a configuration
    UNAVAILABLE = "llm_unavailable"
    INVALID = "llm_output_invalid"


@dataclass(frozen=True)
class CallRecord:
    provider: str
    model: str
    purpose: LlmPurpose
    prompt_version: str
    attempt: int
    status: LlmCallStatus
    usage: Usage
    latency_ms: int
    cost_usd: Decimal
    request_hash: str
    output_json: dict[str, Any] | None = None
    error_detail: str | None = None


@dataclass
class StructuredResult[T: BaseModel]:
    value: T | None
    failure: Failure | None
    calls: list[CallRecord] = field(default_factory=list)
    repaired: bool = False
    detail: str | None = None

    @property
    def ok(self) -> bool:
        return self.value is not None

    @property
    def cost_usd(self) -> Decimal:
        return sum((c.cost_usd for c in self.calls), Decimal("0"))


class OutputInvalid(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def extract_json(text: str) -> Any:
    """Parse the model's JSON, tolerating a Markdown fence or prose around one object."""
    fenced = _FENCE.match(text)
    candidate = fenced.group(1) if fenced else text.strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start == -1 or end <= start:
            raise OutputInvalid(["output is not JSON"]) from None
        try:
            return json.loads(candidate[start:end + 1])
        except json.JSONDecodeError as exc:
            raise OutputInvalid([f"output is not valid JSON: {exc.msg}"]) from None


def parse_and_check[T: BaseModel](text: str, schema: type[T],
                                  check: Callable[[T], list[str]] | None) -> T:
    data = extract_json(text)
    try:
        value = schema.model_validate(data)
    except ValidationError as exc:
        # include_input=False: error messages must not echo (possibly personal) content
        raise OutputInvalid([
            f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}"
            for e in exc.errors(include_input=False, include_url=False)]) from None
    problems = check(value) if check else []
    if problems:
        raise OutputInvalid(problems)
    return value


def request_hash(client: LlmClient, request: LlmRequest) -> str:
    return sha256_hex({"provider": client.provider, "model": client.model,
                       "purpose": request.purpose, "prompt_version": request.prompt_version,
                       "schema": request.schema_name,
                       "messages": [[m.role, m.content] for m in request.messages]})


def repair_request(request: LlmRequest, bad_output: str, errors: list[str], *,
                   cut_off: bool = False) -> LlmRequest:
    listed = "\n".join(f"- {e}" for e in errors[:20])
    # A reply cut off at the token limit is often a loop (on dev, a 3B model wrote
    # "1234567890" over and over inside one argument). Echoing all of it back gave the same loop
    # again at temperature 0, so only its start is shown.
    shown = bad_output[:CUT_OFF_ECHO_CHARS] + " …[cut off]" if cut_off else bad_output[:4000]
    return request.with_messages(
        Message("assistant", shown),
        Message("user", "Your previous reply was rejected by the validator:\n"
                        f"{listed}\nReply again with one corrected JSON object only, "
                        "following the schema and the rules above."))


_STATUS = {LlmTimeout: LlmCallStatus.TIMEOUT, LlmRateLimited: LlmCallStatus.RATE_LIMITED,
           LlmRefused: LlmCallStatus.REFUSED, LlmProviderError: LlmCallStatus.PROVIDER_ERROR}


def call_structured[T: BaseModel](
        client: LlmClient | None, request: LlmRequest, schema: type[T], *,
        check: Callable[[T], list[str]] | None = None, max_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        timer: Callable[[], float] = time.perf_counter, local_model: bool = False,
) -> StructuredResult[T]:
    if client is None:
        return StructuredResult(None, Failure.DISABLED, detail="no LLM provider configured")
    result: StructuredResult[T] = StructuredResult(None, None)
    current = request
    transient_failures = 0
    repairs = 0

    def record(status: LlmCallStatus, usage: Usage, started: float,
               output: dict[str, Any] | None = None, error: str | None = None) -> None:
        cost, _known = cost_usd(client.provider, client.model, usage, local=local_model)
        result.calls.append(CallRecord(
            provider=client.provider, model=client.model, purpose=request.purpose,
            prompt_version=request.prompt_version, attempt=len(result.calls) + 1, status=status,
            usage=usage, latency_ms=max(0, round((timer() - started) * 1000)), cost_usd=cost,
            request_hash=request_hash(client, current), output_json=output,
            error_detail=None if error is None else scrub(error)[:MAX_ERROR_CHARS]))

    while True:
        started = timer()
        try:
            response = client.complete(current)
        except LlmError as exc:
            status = next((s for cls, s in _STATUS.items() if isinstance(exc, cls)),
                          LlmCallStatus.PROVIDER_ERROR)
            record(status, Usage(), started, error=f"{type(exc).__name__}: {exc}")
            if isinstance(exc, LlmRefused):
                result.failure, result.detail = Failure.INVALID, "model refused to answer"
                return result
            if not exc.transient or transient_failures >= max_retries:
                result.failure = Failure.UNAVAILABLE
                result.detail = f"{type(exc).__name__} after {len(result.calls)} call(s)"
                return result
            transient_failures += 1
            # B311: retry jitter spreads load; nobody gains by predicting it
            sleep(random.uniform(0, BACKOFF_BASE_SECONDS * 2 ** transient_failures))  # nosec B311
            continue

        try:
            value = parse_and_check(response.text, schema, check)
        except OutputInvalid as invalid:
            cut_off = response.finish_reason in CUT_OFF_REASONS
            errors = [*([f"the reply was cut off at the {current.max_output_tokens}-token limit "
                         "before the JSON object ended; reply with a much shorter object (short "
                         "text, no long numbers or repeated text)"] if cut_off else []),
                      *invalid.errors]
            record(LlmCallStatus.INVALID_OUTPUT, response.usage, started, error="; ".join(errors))
            if repairs >= MAX_REPAIRS:
                result.failure = Failure.INVALID
                result.detail = "; ".join(errors)[:MAX_ERROR_CHARS]
                return result
            repairs += 1
            result.repaired = True
            current = repair_request(request, response.text, errors, cut_off=cut_off)
            continue

        record(LlmCallStatus.OK, response.usage, started,
               output=scrub(to_jsonable(redact(value.model_dump(mode="json")))))
        result.value = value
        return result
