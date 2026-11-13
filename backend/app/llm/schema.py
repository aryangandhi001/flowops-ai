"""JSON Schema helpers for what is *sent* to a provider.

Two schemas exist for every call, on purpose:

* the **validation model** (Pydantic, full constraints: patterns, lengths, ranges), applied by
  :mod:`app.llm.structured` to every provider's output;
* the **sent schema**, used by the provider for constrained decoding. Providers support different
  subsets of JSON Schema (Anthropic rejects length/range keywords; Ollama's grammar converter
  fails on regex escapes such as ``\\d``), so the sent schema drops what the provider cannot
  handle, and may be *tighter* where the caller knows more (an ``enum`` of the ids actually
  offered). Constrain at the source when possible; validate always.
"""

from collections.abc import Iterable, Sequence
from typing import Any

CONSTRAINT_KEYWORDS = frozenset({
    "minLength", "maxLength", "minItems", "maxItems", "uniqueItems", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "pattern", "default",
})


def strip_keywords(schema: Any, keywords: Iterable[str] = CONSTRAINT_KEYWORDS) -> Any:
    """Deep copy of ``schema`` without ``keywords`` (property *names* are never touched)."""
    drop = frozenset(keywords)

    def walk(node: Any, in_properties: bool = False) -> Any:
        if isinstance(node, dict):
            if in_properties:                       # keys here are field names, not keywords
                return {k: walk(v) for k, v in node.items()}
            return {k: walk(v, in_properties=(k == "properties"))
                    for k, v in node.items() if k not in drop}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


def with_choice_enum(schema: dict[str, Any], field: str, ids: Sequence[str]) -> dict[str, Any]:
    """Restrict ``field`` to one of ``ids`` or null in the schema sent to the provider."""
    tightened = dict(schema)
    properties = dict(tightened["properties"])
    properties[field] = {"anyOf": [{"type": "string", "enum": list(ids)}, {"type": "null"}],
                         "title": properties[field].get("title", field)}
    tightened["properties"] = properties
    return tightened
