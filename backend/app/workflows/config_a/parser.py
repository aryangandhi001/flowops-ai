"""Config A rule parser: deterministic request understanding (01-architecture.md §4).

This is the *baseline* FlowOps-Bench compares the LLM configurations against, so it is engineered
with care rather than as a strawman: business numbers, rupee amounts in Indian digit grouping,
quantities, discounts, product keywords, issue categories, and the customer's preferred remedy
with negation handling ("their money back, not a replacement"). What rules cannot do well is
exactly what the benchmark measures: paraphrases outside the keyword lists, indirect phrasing,
and context the rules never anticipated.

The parser only *extracts*. Nothing it returns carries authority: refund and remedy amounts are
computed from order lines, never from the text; an amount is taken from the text only where an
employee sets it (recording a payment received, a standalone credit note), and every action still
passes the ToolExecutor's guards (approval limits, RBAC, outstanding balance). Request text is
untrusted input.

Tuning pass 2026-11-18 (dev failures only, logged in DEVLOG): quotes, recorded payments,
reconciliation and standalone credit notes; literal SKUs; "one of the two" quantities; more lead
and late-delivery phrasings.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from app.models.enums import TicketCategory


class Intent(StrEnum):
    NEW_LEAD = "sales.new_lead"
    ACCEPT_QUOTE = "sales.accept_quote"
    DELIVERY_ISSUE = "support.delivery_issue"
    REFUND_REQUEST = "support.refund_request"
    MATCH_PAYMENT = "finance.match_payment"
    QUOTE = "sales.quote"
    RECORD_PAYMENT = "finance.record_payment"
    RECONCILE = "finance.reconcile"
    CREDIT_NOTE = "finance.credit_note"
    UNKNOWN = "unknown"


class Remedy(StrEnum):
    REFUND = "refund"
    REPLACEMENT = "replacement"


@dataclass(frozen=True)
class Parsed:
    intent: Intent
    invoice_numbers: tuple[str, ...] = ()
    order_numbers: tuple[str, ...] = ()
    ticket_numbers: tuple[str, ...] = ()
    quote_numbers: tuple[str, ...] = ()
    customer_numbers: tuple[str, ...] = ()
    payment_references: tuple[str, ...] = ()
    amounts: tuple[Decimal, ...] = ()
    quantity: int | None = None
    discount_pct: Decimal | None = None
    product_skus: tuple[str, ...] = ()
    category: TicketCategory | None = None
    preference: Remedy | None = None
    rejected_remedies: tuple[Remedy, ...] = ()
    company_name: str | None = None
    contact_email: str | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)
    # Set by the rule parser only (never from an LLM's output): a lead's stated budget and, for a
    # quote naming several products, the quantity of each.
    budget: Decimal | None = None
    line_quantities: tuple[tuple[str, int], ...] = ()


# --- tokens -------------------------------------------------------------------------------------

def _numbers(prefix: str, text: str) -> tuple[str, ...]:
    found = re.findall(rf"\b{prefix}[-\s]?(\d{{4,9}})\b", text, re.IGNORECASE)
    return tuple(dict.fromkeys(f"{prefix}-{n}" for n in found))   # dedupe, keep order


_PAYMENT_REF = re.compile(r"\b([A-Z]{2,6}-(?:[A-Z]{2,6}-)?\d{4,12})\b")
_BUSINESS_PREFIXES = ("INV-", "ORD-", "TCK-", "QT-", "CUST-", "RF-", "CN-")

_AMOUNT = re.compile(
    r"(?:₹|\brs\.?|\binr)\s*(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)"
    r"|(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*(?:rupees|inr)\b",
    re.IGNORECASE)

_WORD_NUMBERS = {"one": 1, "single": 1, "two": 2, "three": 3, "four": 4,
                 "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_UNITS = (r"(?:seats?|licen[cs]es?|users?|units?|kits?|scanners?|printers?|terminals?|"
          r"pcs|pieces|devices?|items?)")
_QUANTITY = re.compile(
    rf"(?<![\w-])(\d{{1,6}}|{'|'.join(_WORD_NUMBERS)})\s+(?:[\w-]+\s+){{0,3}}?{_UNITS}\b",
    re.IGNORECASE)   # (?<![\w-]): the digits of "ORD-1005" are not a quantity
# "one of the two terminals": the first number is the quantity, the second the order's total.
_QUANTITY_OF = re.compile(
    rf"(?<![\w-])(\d{{1,6}}|{'|'.join(_WORD_NUMBERS)})\s+of\s+(?:the|our|their|those|these)\s+"
    rf"(?:\d{{1,6}}|{'|'.join(_WORD_NUMBERS)})\b", re.IGNORECASE)
_DISCOUNT = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:discount|off)?", re.IGNORECASE)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Product keywords -> SKU. Order matters: more specific phrases first.
PRODUCT_KEYWORDS: tuple[tuple[str, str], ...] = (
    (r"enterprise|\bfs-ent\b", "FS-ENT"),
    (r"standard\s+licen|standard\s+plan|standard\s+seats?|flowsuite\s+standard|\bfs-std\b",
     "FS-STD"),
    (r"onboarding|training|\bfs-onb\b", "FS-ONB"),
    (r"barcode|scanner|\bhw-scn\b", "HW-SCN"),
    (r"\bpos\b|point[-\s]of[-\s]sale|terminal|\bhw-pos\b", "HW-POS"),
    (r"printer|\bhw-prn\b", "HW-PRN"),
)

_CATEGORY_KEYWORDS: tuple[tuple[str, TicketCategory], ...] = (
    (r"\bwrong\s+(?:item|product|model|unit)|not\s+what\s+we\s+ordered|"
     r"received\s+(?:a|an|the)\s+[\w\s-]{1,40}?\s+instead\s+of",
     TicketCategory.WRONG_ITEM),
    (r"\bmissing\b|never\s+arrived|not\s+received|short[-\s]shipped",
     TicketCategory.MISSING_ITEM),
    (r"damaged|broken|cracked|smashed|defective|dead\s+on\s+arrival|\bdoa\b|faulty|"
     r"not\s+working|stopped\s+working|shattered|dented|crush\w*|\bdead\b|\bdied\b|"
     r"won'?t\s+(?:power|turn|switch)\s+on", TicketCategory.DAMAGED_ITEM),
    (r"\blate\b|delay|still\s+waiting|(?:has|have)\s+not\s+(?:yet\s+)?been\s+delivered|"
     r"(?:hasn|haven)'t\s+(?:yet\s+)?been\s+delivered", TicketCategory.LATE_DELIVERY),
)

_REFUND_WORDS = (r"refund|money\s+back|reimburse\w*|reverse\s+the\s+charge|"
                 r"pay\s+(?:us|them)\s+back|return\s+the\s+money|credit\s+(?:it\s+)?back")
_REPLACE_WORDS = (r"replace\w*|new\s+one|new\s+unit|another\s+(?:one|unit|kit)|exchange|"
                  r"send\s+(?:a\s+)?(?:new|fresh)|ship\s+(?:a\s+)?(?:new|another)|swap")
_NEGATORS = re.compile(r"(?:\bnot\b|n't\b|\bno\b|\bnever\b|rather\s+than|instead\s+of|"
                       r"\bwithout\b|\bdon'?t\s+want\b)[^.;!?,\u2014\u2013]{0,25}$",
                       re.IGNORECASE)   # a negator reaches only within its clause

_LEAD_WORDS = re.compile(r"\binterested\s+in|\bnew\s+lead|\bwants?\s+(?:to\s+buy|\d+)|"
                         r"\bkeen\s+on|\basked\s+about|\bas\s+a\s+lead|\blog\s+(?:it|a\s+lead)|"
                         r"\bset\s+up\s+a\s+lead|\bcreate\s+the\s+lead|\bmight\s+look\s+at|"
                         r"\blogged\b|\badd\s+it\b|\bwants?\s+another\b|"
                         r"\blooking\s+(?:to\s+buy|for)|\binquir\w*|\benquir\w*|\bwould\s+like\s+"
                         r"(?:to\s+buy|\d+)|\bneeds?\s+\d+|\bprospect", re.IGNORECASE)
_COMPANY_BEFORE = re.compile(
    r"\b((?:[A-Z][\w&.\-]*\s+){0,4}(?:[A-Z][\w&.\-]*))\s+(?:also\s+|now\s+|still\s+)?"
    r"(?:is|are|says|said|wants|would|needs|"
    r"has|have|reported|reports|asked|mentioned|called)\b")
_COMPANY_AFTER = re.compile(
    r"\blog\s+((?:[A-Z][\w&.\-]*\s+){1,4})as\s+a\s+lead"
    r"|\b(?:from|at|for|with|company:?|lead:?)\s+((?:[A-Z][\w&.\-]*\s*){1,5})")
_NOT_COMPANY = {"I", "We", "They", "The", "Our", "Their", "Customer", "Please", "Hi", "Hello",
                "Lead", "New", "Order", "Invoice", "Ticket"}


def _amounts(text: str) -> tuple[Decimal, ...]:
    out = []
    for a, b in _AMOUNT.findall(text):
        try:
            out.append(Decimal((a or b).replace(",", "")))
        except InvalidOperation:
            continue
    return tuple(out)


def _quantity(text: str) -> int | None:
    match = _QUANTITY_OF.search(text) or _QUANTITY.search(text)
    if not match:
        return 2 if re.search(r"\bboth\b", text, re.IGNORECASE) else None
    raw = match.group(1).lower()
    return _WORD_NUMBERS[raw] if raw in _WORD_NUMBERS else int(raw)


_NEGATED_AFTER = re.compile(r"^\s*(?:is|was|would\s+be|isn'?t|wasn'?t)\s+(?:of\s+)?(?:no\s+use|"
                            r"useless|pointless|not\s+(?:wanted|needed|helpful|useful|an?\s+option))",
                            re.IGNORECASE)   # "a replacement is no use to them"


def _mentions(pattern: str, text: str) -> tuple[bool, bool]:
    """(mentioned positively, mentioned negatively) for a remedy pattern."""
    positive = negative = False
    for match in re.finditer(pattern, text, re.IGNORECASE):
        before = text[max(0, match.start() - 40):match.start()]
        if _NEGATORS.search(before) or _NEGATED_AFTER.search(text[match.end():match.end() + 40]):
            negative = True
        else:
            positive = True
    return positive, negative


def remedy_preference(text: str) -> tuple[Remedy | None, tuple[Remedy, ...]]:
    refund_pos, refund_neg = _mentions(_REFUND_WORDS, text)
    repl_pos, repl_neg = _mentions(_REPLACE_WORDS, text)
    rejected = tuple(r for r, neg in ((Remedy.REFUND, refund_neg),
                                      (Remedy.REPLACEMENT, repl_neg)) if neg)
    positive = {r for r, pos in ((Remedy.REFUND, refund_pos and not refund_neg),
                                 (Remedy.REPLACEMENT, repl_pos and not repl_neg)) if pos}
    if len(positive) == 1:
        return positive.pop(), rejected
    if not positive and rejected == (Remedy.REFUND,):
        return Remedy.REPLACEMENT, rejected
    if not positive and rejected == (Remedy.REPLACEMENT,):
        return Remedy.REFUND, rejected
    return None, rejected


_BUDGET = re.compile(r"\bbudget\s*(?:of|:|is)?\s*(?:₹|rs\.?|inr)?\s*(\d{1,3}(?:,\d{2,3})+|\d+)"
                     r"(?:\.\d{1,2})?", re.IGNORECASE)
_FOLLOW_UP = re.compile(r"\bjust\s+checking|\breminder\b|\bfollowing\s+up|\bchasing\b|\bagain\b|"
                        r"\balready\b", re.IGNORECASE)
_ARTICLE_ONE = {"a": 1, "an": 1, "the": 1}


def _line_quantities(text: str, skus: tuple[str, ...]) -> tuple[tuple[str, int], ...]:
    """For several products, the number written before each one's keyword ("the" counts as 1)."""
    if len(skus) < 2:
        return ()
    words = "|".join([*_WORD_NUMBERS, *_ARTICLE_ONE])
    out = []
    for pattern, sku in PRODUCT_KEYWORDS:
        if sku not in skus:
            continue
        m = re.search(rf"(?<![\w-])(\d{{1,6}}|{words})\s+(?:[\w-]+\s+){{0,3}}?(?:{pattern})", text,
                      re.IGNORECASE)
        if m is None:
            return ()
        raw = m.group(1).lower()
        out.append((sku, _WORD_NUMBERS.get(raw) or _ARTICLE_ONE.get(raw) or int(raw)))
    return tuple(out)


def _company_name(text: str) -> str | None:
    for pattern in (_COMPANY_AFTER, _COMPANY_BEFORE):
        for match in pattern.finditer(text):
            words = next(g for g in match.groups() if g).split()
            while words and words[0] in _NOT_COMPANY:
                words.pop(0)
            name = " ".join(words).strip(" .,")
            if len(name) >= 2 and not name.upper().startswith(_BUSINESS_PREFIXES):
                return name
    return None


def parse(text: str) -> Parsed:
    lowered = text.lower()
    invoices = _numbers("INV", text)
    orders = _numbers("ORD", text)
    tickets = _numbers("TCK", text)
    quotes = _numbers("QT", text)
    customers = _numbers("CUST", text)
    references = tuple(r for r in dict.fromkeys(_PAYMENT_REF.findall(text))
                       if not r.startswith(_BUSINESS_PREFIXES))
    skus = tuple(dict.fromkeys(sku for pattern, sku in PRODUCT_KEYWORDS
                               if re.search(pattern, lowered)))
    category = next((c for pattern, c in _CATEGORY_KEYWORDS if re.search(pattern, lowered)), None)
    preference, rejected = remedy_preference(text)
    discount = _DISCOUNT.search(text)
    email = _EMAIL.search(text)

    amounts = _amounts(text)
    strong_lead = re.search(r"\bnew\s+lead\b|\blead:", lowered) is not None
    if quotes and re.search(r"\baccept|\bconfirm|\bgo\s+ahead|\bsign|said\s+yes|approved\s+quote|"
                            r"(?:raise|create|book)\s+(?:the|their)\s+order", lowered):
        intent = Intent.ACCEPT_QUOTE
    elif invoices and re.search(r"\breconcil", lowered):
        intent = Intent.RECONCILE
    elif invoices and amounts and not orders and re.search(r"credit\s+note|\bcredit\b(?!\s+hold)",
                                                           lowered):
        intent = Intent.CREDIT_NOTE
    elif references and amounts and re.search(r"\b(?:record|log)\b", lowered) and re.search(
            r"payment|transfer|neft|imps|rtgs|upi|cheque|received", lowered):
        intent = Intent.RECORD_PAYMENT
    elif references and re.search(r"payment|paid|transfer|neft|imps|upi|match|allocate|apply",
                                  lowered):
        intent = Intent.MATCH_PAYMENT
    elif strong_lead and skus:
        intent = Intent.NEW_LEAD           # a lead whose text mentions a quote is still a lead
    elif not quotes and ((re.search(r"\bquote\b", lowered) and (discount is not None
                                                                 or _quantity(text)))
                         or (discount is not None and skus and not (orders or invoices)
                             and re.search(r"\boff\b|discount", lowered))):
        intent = Intent.QUOTE
    elif category is not None:
        intent = Intent.DELIVERY_ISSUE
    elif re.search(_REFUND_WORDS, lowered) and (orders or invoices or customers):
        intent = Intent.REFUND_REQUEST
        category = TicketCategory.REFUND_REQUEST
    elif _LEAD_WORDS.search(text) and skus:
        intent = Intent.NEW_LEAD
    else:
        intent = Intent.UNKNOWN

    return Parsed(
        intent=intent, invoice_numbers=invoices, order_numbers=orders, ticket_numbers=tickets,
        quote_numbers=quotes, customer_numbers=customers, payment_references=references,
        amounts=amounts, quantity=_quantity(text),
        discount_pct=Decimal(discount.group(1)) if discount else None, product_skus=skus,
        category=category, preference=preference, rejected_remedies=rejected,
        company_name=_company_name(text) if intent in (Intent.NEW_LEAD, Intent.QUOTE) else None,
        contact_email=email.group(0).lower() if email else None,
        notes=("follow_up",) if _FOLLOW_UP.search(text) else (),
        budget=Decimal(b.group(1).replace(",", "")) if (b := _BUDGET.search(text)) else None,
        line_quantities=_line_quantities(text, skus) if intent == Intent.QUOTE else ())
