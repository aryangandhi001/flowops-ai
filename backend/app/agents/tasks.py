"""The four narrow LLM tasks of Config C (``01`` §5, ``03`` §2.2).

Each task: builds a prompt from a versioned template and *redacted* facts, makes one structured
call (retry / one repair / typed failure, see :mod:`app.llm.structured`), validates the output
against the request's own facts, and on any failure returns a deterministic fallback together
with the escalation reason the caller should use if the fallback is not good enough.

None of these functions touch the database or decide permissions. Their output is advice that
the playbook, policy engine and ToolExecutor still check.
"""

import dataclasses
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from app.agents.factcheck import unsupported_in_outcome, unsupported_in_text
from app.agents.prompt_loader import fence_untrusted, load_prompt
from app.agents.schemas import Choice, Explanation, OptionChoice, Understanding
from app.core.canonical import to_jsonable
from app.llm.base import LlmClient, LlmRequest, Message
from app.llm.schema import with_choice_enum
from app.llm.structured import CallRecord, Failure, StructuredResult, call_structured
from app.models.enums import EscalationReason, LlmPurpose, TicketCategory
from app.observability.logging import redact
from app.workflows.config_a.parser import PRODUCT_KEYWORDS, Intent, Parsed, Remedy, parse

CATALOG_SKUS: tuple[str, ...] = tuple(dict.fromkeys(sku for _, sku in PRODUCT_KEYWORDS))
Source = Literal["llm", "fallback"]

_FAILURE_REASON = {Failure.UNAVAILABLE: EscalationReason.LLM_UNAVAILABLE,
                   Failure.INVALID: EscalationReason.LLM_OUTPUT_INVALID}


def _facts_json(value: Any) -> str:
    return json.dumps(to_jsonable(redact(value)), ensure_ascii=False, sort_keys=True)


def _request(name: str, purpose: LlmPurpose, system: str, user: str,
             schema: type[Any], max_tokens: int,
             sent_schema: dict[str, Any] | None = None) -> LlmRequest:
    prompt = load_prompt(name)
    return LlmRequest(purpose=purpose, prompt_version=prompt.version,
                      messages=(Message("system", system), Message("user", user)),
                      json_schema=sent_schema or schema.model_json_schema(), schema_name=name,
                      max_output_tokens=max_tokens)


# --- understand -------------------------------------------------------------------------------


@dataclass(frozen=True)
class UnderstandResult:
    parsed: Parsed
    source: Source
    llm_failure: Failure | None = None
    calls: list[CallRecord] = field(default_factory=list)
    detail: str | None = None
    needs_clarification: bool = False

    @property
    def escalation(self) -> EscalationReason | None:
        """Why the run cannot proceed on this understanding, or None if it can."""
        if self.parsed.intent != Intent.UNKNOWN and not self.needs_clarification:
            return None
        if self.llm_failure in _FAILURE_REASON:
            return _FAILURE_REASON[self.llm_failure]
        return EscalationReason.MISSING_INFORMATION


def check_understanding(text: str, u: Understanding,
                        skus: Sequence[str] = CATALOG_SKUS) -> list[str]:
    problems = unsupported_in_text(
        text,
        ids=[*u.invoice_numbers, *u.order_numbers, *u.ticket_numbers, *u.quote_numbers,
             *u.customer_numbers],
        references=u.payment_references,
        emails=[u.contact_email] if u.contact_email else [],
        phrases=[u.company_name] if u.company_name else [])
    problems += [f"product_skus: {s} is not in the catalog" for s in u.product_skus
                 if s not in skus]
    if u.preference is not None and u.preference in u.rejected_remedies:
        problems.append("preference is also listed in rejected_remedies")
    if u.category is not None and u.intent not in (Intent.DELIVERY_ISSUE,
                                                   Intent.REFUND_REQUEST, Intent.UNKNOWN):
        problems.append("category is only for support requests")
    if u.intent == Intent.QUOTE and (u.quote_numbers or parse(text).quote_numbers):
        # The quote playbook never reads a quote number: a new quote has none yet. Found on the
        # benchmark (SAL-008): "signed quote QT-1002 ... create the order" read as a new quote.
        problems.append("intent sales.quote is for a new quote, which has no number yet; a "
                        "request about an existing quote (QT-...) that was accepted, signed or "
                        "confirmed is sales.accept_quote")
    return problems


def to_parsed(u: Understanding) -> Parsed:
    """The LLM's understanding in the rule parser's shape, so the same playbooks consume it."""
    return Parsed(
        intent=u.intent, invoice_numbers=tuple(dict.fromkeys(u.invoice_numbers)),
        order_numbers=tuple(dict.fromkeys(u.order_numbers)),
        ticket_numbers=tuple(dict.fromkeys(u.ticket_numbers)),
        quote_numbers=tuple(dict.fromkeys(u.quote_numbers)),
        customer_numbers=tuple(dict.fromkeys(u.customer_numbers)),
        payment_references=tuple(dict.fromkeys(u.payment_references)),
        amounts=tuple(Decimal(a) for a in u.amounts), quantity=u.quantity,
        discount_pct=Decimal(u.discount_pct) if u.discount_pct else None,
        product_skus=tuple(dict.fromkeys(u.product_skus)),
        category=(TicketCategory.REFUND_REQUEST
                  if u.intent == Intent.REFUND_REQUEST and u.category is None else u.category),
        preference=u.preference, rejected_remedies=tuple(u.rejected_remedies),
        company_name=u.company_name,
        contact_email=u.contact_email.lower() if u.contact_email else None,
        notes=("source: llm", f"confidence: {u.confidence}"))


_ID_FIELDS = ("invoice_numbers", "order_numbers", "ticket_numbers", "quote_numbers",
              "customer_numbers", "payment_references")


def complete_from_rules(llm: Parsed, rules: Parsed) -> tuple[Parsed, list[str]]:
    """Fill what the model left out with what the rule parser reads verbatim from the text.

    The model decides the intent and the soft fields (category, preference). Exact tokens it
    omitted are added back: business numbers (union), and the products, quantity, discount,
    amounts and email when the model gave none. Found by the first benchmark run: a 3B model
    dropped "CUST-1006" (so a refund crossed customers), "5 scanners" (so the quantity check
    never ran) and literal SKUs such as "FS-STD" (so every lead stopped at "which product?");
    the third dev run added "an 8% discount" (the quote went out at list price)."""
    changes: dict[str, Any] = {}
    for name in _ID_FIELDS:
        merged = tuple(dict.fromkeys((*getattr(llm, name), *getattr(rules, name))))
        if merged != getattr(llm, name):
            changes[name] = merged
    if not llm.product_skus and rules.product_skus:
        changes["product_skus"] = rules.product_skus
    if llm.quantity is None and rules.quantity is not None:
        changes["quantity"] = rules.quantity
    if llm.discount_pct is None and rules.discount_pct is not None:
        changes["discount_pct"] = rules.discount_pct
    if not llm.amounts and rules.amounts:
        changes["amounts"] = rules.amounts
    if llm.contact_email is None and rules.contact_email is not None:
        changes["contact_email"] = rules.contact_email
    if not changes:
        return llm, []
    filled = sorted(changes)
    return dataclasses.replace(llm, **changes,
                               notes=(*llm.notes, f"filled by rules: {', '.join(filled)}")), filled


def understand(client: LlmClient | None, text: str, *, skus: Sequence[str] = CATALOG_SKUS,
               **call_options: Any) -> UnderstandResult:
    prompt = load_prompt("understand")
    system = prompt.render(
        intents=", ".join(i.value for i in Intent), catalog=", ".join(skus),
        categories=", ".join(c.value for c in TicketCategory))
    request = _request("understand", LlmPurpose.UNDERSTAND, system, fence_untrusted(text),
                       Understanding, 600)
    result: StructuredResult[Understanding] = call_structured(
        client, request, Understanding, check=lambda u: check_understanding(text, u, skus),
        **call_options)
    if result.value is not None:
        parsed, _ = complete_from_rules(to_parsed(result.value), parse(text))
        return UnderstandResult(parsed, "llm", calls=result.calls,
                                needs_clarification=result.value.needs_clarification)
    # Fallback: the deterministic rule parser (Config A's understanding).
    return UnderstandResult(parse(text), "fallback", result.failure, result.calls,
                            result.detail)


# --- disambiguate -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    id: str
    facts: dict[str, Any]


@dataclass(frozen=True)
class ChoiceResult:
    chosen: str | None
    source: Source
    llm_failure: Failure | None = None
    calls: list[CallRecord] = field(default_factory=list)
    reason: str | None = None

    @property
    def escalation(self) -> EscalationReason | None:
        return None if self.chosen is not None else EscalationReason.AMBIGUOUS_MATCH


def _in_list(field_name: str, value: str | None, allowed: Sequence[str]) -> list[str]:
    if value is not None and value not in allowed:
        return [f"{field_name}: {value!r} is not one of the listed ids {list(allowed)}"]
    return []


def disambiguate(client: LlmClient | None, text: str, candidates: Sequence[Candidate],
                 **call_options: Any) -> ChoiceResult:
    if not candidates:
        return ChoiceResult(None, "fallback")
    if len(candidates) == 1:
        return ChoiceResult(candidates[0].id, "fallback", reason="only one candidate")
    ids = [c.id for c in candidates]
    listing = "\n".join(f'- {{"id": "{c.id}", "facts": {_facts_json(c.facts)}}}'
                        for c in candidates)
    system = load_prompt("disambiguate").render(candidates=listing)
    request = _request("disambiguate", LlmPurpose.DISAMBIGUATE, system, fence_untrusted(text),
                       Choice, 200, with_choice_enum(Choice.model_json_schema(), "choice_id", ids))
    result = call_structured(client, request, Choice,
                             check=lambda c: _in_list("choice_id", c.choice_id, ids),
                             **call_options)
    if result.value is None:
        return ChoiceResult(None, "fallback", result.failure, result.calls, result.detail)
    chosen = result.value.choice_id
    if chosen is not None and not has_distinguishing_evidence(text, chosen, candidates):
        return ChoiceResult(None, "llm", calls=result.calls,
                            reason=f"model chose {chosen}, but nothing in the request "
                                   "distinguishes it from the other candidates")
    return ChoiceResult(chosen, "llm", calls=result.calls, reason=result.value.reason)


def _tokens(value: Any) -> set[str]:
    """Lower-case words of 3+ characters (plural 's' dropped), ISO dates and SKUs in a value."""
    raw = json.dumps(value, default=str).lower() if not isinstance(value, str) else value.lower()
    words = set(re.findall(r"\d{4}-\d{2}-\d{2}|[a-z]{2}-[a-z]{3}|[a-z]{3,}|\d{3,}", raw))
    return {w[:-1] if w.endswith("s") and len(w) > 3 and w.isalpha() else w for w in words}


def has_distinguishing_evidence(text: str, chosen: str,
                                candidates: Sequence[Candidate]) -> bool:
    """Does the request mention something true of the chosen candidate and of no other?

    A model asked to pick between two orders will often pick one even when the request names
    nothing that tells them apart (found by the first benchmark run: "something in their recent
    delivery is broken" became a replacement for one of two orders). Picking without evidence
    is guessing, so it becomes "cannot tell" and a human picks."""
    by_id = {c.id: _tokens({"id": c.id, **c.facts}) for c in candidates}
    others = set().union(*(t for cid, t in by_id.items() if cid != chosen))
    return bool((by_id.get(chosen, set()) - others) & _tokens(text))


# --- select_option ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Option:
    id: str
    description: str


def select_option(client: LlmClient | None, text: str, options: Sequence[Option], *,
                  default: str | None = None, **call_options: Any) -> ChoiceResult:
    """Choose among options policy already permits; ``default`` is the deterministic rule."""
    ids = [o.id for o in options]
    if default is not None and default not in ids:
        raise ValueError(f"default {default!r} is not an option")
    if len(options) <= 1:
        return ChoiceResult(ids[0] if ids else None, "fallback", reason="no choice to make")
    listing = "\n".join(f'- {{"id": "{o.id}", "description": {json.dumps(o.description)}}}'
                        for o in options)
    system = load_prompt("select_option").render(options=listing)
    request = _request("select_option", LlmPurpose.SELECT, system, fence_untrusted(text),
                       OptionChoice, 200,
                       with_choice_enum(OptionChoice.model_json_schema(), "option_id", ids))
    result = call_structured(client, request, OptionChoice,
                             check=lambda c: _in_list("option_id", c.option_id, ids),
                             **call_options)
    if result.value is None:
        return ChoiceResult(default, "fallback", result.failure, result.calls, result.detail)
    if result.value.option_id is None:      # "no stated preference": the standard rule applies
        return ChoiceResult(default, "llm", calls=result.calls, reason=result.value.reason)
    return ChoiceResult(result.value.option_id, "llm", calls=result.calls,
                        reason=result.value.reason)


# --- explain ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class ExplainResult:
    text: str
    source: Source
    llm_failure: Failure | None = None
    calls: list[CallRecord] = field(default_factory=list)


def explain(client: LlmClient | None, outcome: dict[str, Any], *, template: str,
            **call_options: Any) -> ExplainResult:
    """An explanation that never blocks completion: any failure returns ``template``."""
    facts = to_jsonable(redact(outcome))
    system = load_prompt("explain").render(outcome=json.dumps(facts, ensure_ascii=False,
                                                              sort_keys=True))
    request = _request("explain", LlmPurpose.EXPLAIN, system,
                       "Write the explanation now.", Explanation, 400)
    result = call_structured(client, request, Explanation,
                             check=lambda e: unsupported_in_outcome(e.explanation, facts),
                             **call_options)
    if result.value is None:
        return ExplainResult(template, "fallback", result.failure, result.calls)
    return ExplainResult(result.value.explanation, "llm", calls=result.calls)


__all__ = ["CATALOG_SKUS", "Candidate", "ChoiceResult", "ExplainResult", "Option", "Remedy",
           "UnderstandResult", "check_understanding", "disambiguate", "explain",
           "select_option", "to_parsed", "understand"]
