"""Hide personal identifiers from a hosted model, and put them back in its answer.

:func:`app.llm.client_from_settings` puts a :class:`MaskingClient` around the adapter of every
**hosted** provider (``Settings.llm_is_local`` decides). It is the last point before the network,
below every agent task, the repair turn and Config B's tool loop, so no prompt can forget it:

    request -> mask every message -> provider -> put values back in the reply -> validation

* Each identifier (:mod:`app.core.pii`) becomes a numbered placeholder such as ``[EMAIL_1]``. The
  model can still say "the contact is [EMAIL_1]" without ever seeing the address.
* The reply gets the real values back *before* it is parsed, so schema validation, the grounding
  checks ("this email must occur in the request") and the playbooks work on real data, unchanged.
* **The map lives in one local variable of one call.** It is never stored, logged or returned. The
  next call builds its own; numbering follows the order of appearance, so a growing conversation
  (Config B) keeps the same numbers without anything being remembered.

A local model gets the bare adapter: its prompts are byte for byte what they were before this
module existed, which the published benchmark numbers depend on (``test_llm_masking.py``).
"""

import json
import re
from dataclasses import replace
from itertools import count

from app.core.pii import PiiKind, find_identifiers
from app.llm.base import LlmClient, LlmRequest, LlmResponse, Message
from app.observability.logging import get_logger

log = get_logger(__name__)

# Models sometimes drop the brackets or change the case; both still name the same placeholder.
_PLACEHOLDER = re.compile(rf"\[?\b({'|'.join(PiiKind)})_(\d{{1,4}})\b\]?", re.IGNORECASE)
_NOTE = ("Personal details in this conversation were replaced by placeholders such as {example}. "
         "Where a field asks for such a value, copy its placeholder exactly as written. Never "
         "invent a placeholder or guess the value behind one.")


class _Masker:
    """The placeholder map of one call."""

    def __init__(self, texts: list[str]) -> None:
        self._by_value: dict[tuple[PiiKind, str], str] = {}
        self._values: dict[str, str] = {}
        self._numbers = {kind: count(1) for kind in PiiKind}
        # A customer may type "[EMAIL_1]" themselves. Numbers already present in the text are
        # skipped, so such a string can never be exchanged for someone's real address.
        self._typed = {self._key(m) for t in texts for m in _PLACEHOLDER.finditer(t)}

    @staticmethod
    def _key(match: re.Match[str]) -> str:
        return f"{match.group(1).upper()}_{int(match.group(2))}"

    @property
    def placeholders(self) -> list[str]:
        return [f"[{key}]" for key in self._values]

    def _placeholder(self, kind: PiiKind, value: str) -> str:
        known = self._by_value.get((kind, value))
        if known is None:
            known = next(key for n in self._numbers[kind]
                         if (key := f"{kind}_{n}") not in self._typed)
            self._by_value[kind, value] = known
            self._values[known] = value
        return f"[{known}]"

    def mask(self, text: str) -> str:
        out, last = [], 0
        for found in find_identifiers(text):
            out += [text[last:found.start],
                    self._placeholder(found.kind, text[found.start:found.end])]
            last = found.end
        return "".join([*out, text[last:]])

    def restore(self, reply: str) -> str:
        """Replies are JSON, so a value goes back in JSON-escaped. Unknown placeholders stay as
        they are and then fail the grounding checks like any other invented value."""
        def value(match: re.Match[str]) -> str:
            real = self._values.get(self._key(match))
            return match.group(0) if real is None else json.dumps(real, ensure_ascii=False)[1:-1]
        return _PLACEHOLDER.sub(value, reply)


class MaskingClient:
    """An :class:`~app.llm.base.LlmClient` that masks what it sends and unmasks what it returns."""

    def __init__(self, inner: LlmClient) -> None:
        self.inner = inner
        self.provider = inner.provider
        self.model = inner.model

    def complete(self, request: LlmRequest) -> LlmResponse:
        masker = _Masker([m.content for m in request.messages])
        messages = tuple(Message(m.role, masker.mask(m.content)) for m in request.messages)
        placeholders = masker.placeholders
        if not placeholders:
            return self.inner.complete(request)
        # The note goes last in the system text, and only when something was masked.
        note = _NOTE.format(example=placeholders[0])
        at = max((i for i, m in enumerate(messages) if m.role == "system"), default=None)
        messages = ((Message("system", note), *messages) if at is None else
                    (*messages[:at], Message("system", f"{messages[at].content}\n\n{note}"),
                     *messages[at + 1:]))
        log.info("llm_prompt_masked", provider=self.provider, model=self.model,
                 purpose=request.purpose, values=len(placeholders),
                 kinds=sorted({p.strip("[]").rsplit("_", 1)[0] for p in placeholders}))
        response = self.inner.complete(replace(request, messages=messages))
        return replace(response, text=masker.restore(response.text))
