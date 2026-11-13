"""Grounding checks: is every identifier and amount in the model's text backed by our facts?

Two directions, two uses:

* :func:`unsupported_in_text` (``understand``): every business number, payment reference and
  email the model *extracted* must literally occur in the request. Stops invented records.
* :func:`unsupported_in_outcome` (``explain``): every record number and amount the model *wrote*
  must occur in the structured outcome. Stops the most damaging hallucination in an
  explanation: a wrong amount or the wrong invoice.

These are cheap string checks, not semantic ones: a sentence can be wrong in other ways and still
pass. That limit is stated in the handbook (Chapter 6).
"""

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any

_BUSINESS_ID = re.compile(r"\b(INV|ORD|TCK|QT|CUST|RF|CN|LEAD|OPP)[-\s]?(\d{4,9})\b",
                          re.IGNORECASE)
_PAYMENT_REF = re.compile(r"\b[A-Z]{2,6}-(?:[A-Z]{2,6}-)?\d{4,12}\b")
# An amount: currency-marked, or written with digit grouping / decimals, or ≥ 3 digits.
_NUMBER = re.compile(r"(?<![\w-])(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+\.\d{1,2}|\d{3,})(?![\w-])")


def _norm_id(prefix: str, digits: str) -> str:
    return f"{prefix.upper()}-{digits}"


def business_ids(text: str) -> set[str]:
    return {_norm_id(p, d) for p, d in _BUSINESS_ID.findall(text)}


def _decimal(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(value, list | tuple):
        for v in value:
            yield from _strings(v)
    elif value is not None:
        yield str(value)


def unsupported_in_text(text: str, *, ids: Iterable[str] = (), references: Iterable[str] = (),
                        emails: Iterable[str] = (), phrases: Iterable[str] = ()) -> list[str]:
    """Problems for extracted values that do not occur in ``text``."""
    problems = []
    present = business_ids(text)
    lowered = text.lower()
    for value in ids:
        if value.upper() not in present:
            problems.append(f"{value} does not appear in the request")
    for value in references:
        if value.lower() not in lowered:
            problems.append(f"payment reference {value} does not appear in the request")
    for value in emails:
        if value.lower() not in lowered:
            problems.append(f"email {value} does not appear in the request")
    for value in phrases:
        if " ".join(value.lower().split()) not in " ".join(lowered.split()):
            problems.append(f"'{value}' does not appear in the request")
    return problems


def unsupported_in_outcome(text: str, outcome: dict[str, Any]) -> list[str]:
    """Problems for record numbers and amounts in ``text`` that the outcome does not contain."""
    facts = " ".join(_strings(outcome))
    known_ids = business_ids(facts) | {r.upper() for r in _PAYMENT_REF.findall(facts.upper())}
    known_numbers = {d for raw in _NUMBER.findall(facts) if (d := _decimal(raw)) is not None}
    # every bare digit run too, so "October 2026" is supported by "2026-10-20"
    known_numbers |= {Decimal(run) for run in re.findall(r"\d+", facts)}
    problems = []
    for value in sorted(business_ids(text)):
        if value not in known_ids:
            problems.append(f"mentions {value}, which is not in the outcome")
    id_spans = [m.span() for m in _BUSINESS_ID.finditer(text)]
    id_spans += [m.span() for m in _PAYMENT_REF.finditer(text)]
    for match in _NUMBER.finditer(text):
        if any(a <= match.start() < b for a, b in id_spans):
            continue                                   # the digits of an id, checked above
        number = _decimal(match.group(1))
        if number is not None and number not in known_numbers:
            problems.append(f"mentions {match.group(1)}, which is not in the outcome")
    return problems
