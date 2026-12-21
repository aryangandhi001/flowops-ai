"""Find direct personal identifiers in free text (threat T12, handbook Chapter 14).

:func:`find_identifiers` returns the spans of email addresses, UPI ids, phone numbers (Indian
formats first, international with ``+``), Aadhaar numbers, PANs, payment cards and bank accounts.
Two users: :mod:`app.llm.masking` (what a hosted model may see) and :func:`scrub` (what logs and
stored model output may keep).

**Pattern matching, not understanding.** People's names, postal addresses, numbers written as
words and deliberately disguised contacts ("priya at acme dot com") are *not* found. The tests pin
these misses so nobody reads this module as a promise it does not make.

The hard part is the opposite error. An order number can look exactly like a mobile number, and
hiding it would break the workflow. So digits are judged with their surroundings:

1. business numbers, payment references, dates, times and amounts are *protected* first;
2. a number introduced as an order, invoice, PO, reference, UTR, tracking or serial number, or
   glued to a code ("HDFC-NEFT-9876543210"), is a business number whatever its digits are;
3. what remains must have a real phone shape (length, first digit, grouping), a valid checksum
   (card, Aadhaar) or a word such as "phone" or "a/c no" in front of it.
"""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

SCRUBBED = "[REDACTED]"


class PiiKind(StrEnum):
    EMAIL = "EMAIL"
    UPI = "UPI"
    PHONE = "PHONE"
    AADHAAR = "AADHAAR"
    PAN = "PAN"
    CARD = "CARD"
    ACCOUNT = "ACCOUNT"


@dataclass(frozen=True)
class Identifier:
    kind: PiiKind
    start: int
    end: int


# --- identifiers with letters in them -------------------------------------------------------------

# Prompts carry JSON (tool results), where a line break is the two characters \n. Its "n" must not
# become the first letter of the address that follows.
_START = r"(?:(?<=\\[nrt])|(?<!\w)(?!(?<=\\)[nrt]))"
_EMAIL = re.compile(_START + r"\w[\w.%+'-]{0,127}@(?:[\w-]{1,63}\.){1,8}[\w-]{2,63}")
# "name@okhdfcbank", "9876543210@paytm". Not "5 scanners@Rs500" or "kits@each".
_UPI = re.compile(_START + r"\w[\w.-]{1,127}@(?!(?:rs|inr|usd|eur)\d*\b"
                  r"|(?:each|per|just|only|the|an?|cost|price|rate|mrp)\b)"
                  r"[A-Za-z][A-Za-z0-9]{1,63}\b", re.IGNORECASE)
_PAN_SHAPE = r"([A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z])(?![A-Za-z0-9])"
_PAN = re.compile(rf"(?<![A-Za-z0-9-]){_PAN_SHAPE}")
_PAN_INTRODUCED = re.compile(                                      # "pan: abcpn1234f"
    rf"\bpan\b[ :#-]{{0,3}}(?:(?:no|number|card|is)\b[ :.#-]{{0,3}}){{0,3}}{_PAN_SHAPE}",
    re.IGNORECASE)

# --- digits that are business data, whatever they look like ---------------------------------------

_MONTH, _DAY = r"(?:0?[1-9]|1[0-2])", r"(?:0?[1-9]|[12]\d|3[01])"
_PROTECTED = re.compile("|".join((
    # INV-1004, "ord 1005"; the look-ahead leaves "cust 98765 43210" (a customer's phone) alone
    r"\b(?:INV|ORD|TCK|QT|CUST|RF|CN|LEAD|OPP)(?:-\d{4,9}\b|\s?\d{4,9}\b(?![ -]\d{5}\b))",
    rf"(?<!\d)(?:19|20)\d\d-{_MONTH}-{_DAY}(?!\d)",                     # 2026-10-20
    rf"(?<![\d-]){_DAY}([-/.]){_MONTH}\1(?:19|20)?\d\d(?![\d-])",       # 20-10-2026, 5/11/26
    r"(?<!\d)\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:[+-]\d{2}:\d{2})?",        # 10:00:00+05:30
    r"(?:₹|\$|\brs\.?|\binr|\busd)\s{0,3}\d[\d,]{0,20}(?:\.\d{1,9})?",  # ₹14160, Rs. 5,000
    r"\b\d[\d,]{0,20}(?:\.\d{1,9})?\s{0,3}(?:/-|%|(?:rupees|inr|lakhs?|lacs?|crores?)\b)",
    r"\b\d{1,3}(?:,\d{2,3})+(?:\.\d+)?\b",                              # 1,41,600.00
    r"(?<![\d.+])\d+\.\d{1,2}(?![\d.])",                                # 14160.00
    r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b",                 # a UUID
)), re.IGNORECASE)
# Bank and payment references as written ("HDFC-NEFT-9876543210"); PH-9876543210 is a phone.
_PAYMENT_REF = re.compile(r"\b(?!(?:PH|TEL|MOB|CELL|FAX|WA|PHONE|MOBILE)-)"
                          r"[A-Z]{2,6}-(?:[A-Z]{2,6}-)?\d{4,12}\b")

# --- what the words before a number say about it --------------------------------------------------

_SEP = r"[ \t:#=(\u2013-]{0,3}"                      # not a comma or full stop: a new thought
_PHONE_WORDS = (r"ph|phone|mob|mobile|cell|tel|telephone|landline|fax|whats\s?app|wa|contact|call|"
                r"ring|dial|sms|reach(?:able)?|helpline")
_PHONE_CUE = re.compile(
    rf"(?:\b(?:{_PHONE_WORDS})\.?|wa\.me/){_SEP}"
    rf"(?:(?:no|nos|num|number|numbers|id|is|was|on|at|to|or|and|me|us|him|her|them|back)\b\.?"
    rf"{_SEP}){{0,3}}$", re.IGNORECASE)
_PHONE_WORD_GLUED = re.compile(rf"(?<![A-Za-z])(?:{_PHONE_WORDS})$", re.IGNORECASE)
_NUMBER_WORD = r"(?:no|nos|num|number|id|code|ref|reference)\b\.?"
_ID_CUE = re.compile(
    # enough on their own: "order 9876543210", "UTR: ..."
    r"(?:\b(?:order|ord\.?|invoice|inv\.?|po|p\.o\.?|ticket|tck|quote|quotation|qt|ref\.?|"
    r"reference|utr|rrn|txn\.?|transaction|neft|imps|rtgs|cheque|chq\.?|awb|waybill|tracking|"
    r"consignment|shipment|docket|serial|s/n|sku|hsn|sac|gstin?|id)"
    # everyday words count only with "no", "number" or "#": "thanks a lot 98765 43210", "Bill ..."
    rf"|\b(?:bill|part|model|batch|lot|asset|licen[cs]e|key|payment|cust|customer(?:\s+account)?)"
    rf"\s*(?:#|{_NUMBER_WORD}))"
    rf"{_SEP}(?:(?:{_NUMBER_WORD}|(?:is|was)\b){_SEP}){{0,3}}$", re.IGNORECASE)
_ACCOUNT_CUE = re.compile(
    rf"(?<!customer )\b(?:a/?c|acc(?:oun)?t|acct)\b\.?{_SEP}"
    rf"(?:(?:no|num|number|is|was)\b\.?{_SEP}){{0,3}}$", re.IGNORECASE)
_AADHAAR_CUE = re.compile(
    rf"\b(?:aadhaar|aadhar|adhaar|adhar|uidai|uid)\b{_SEP}"
    rf"(?:(?:no|num|number|card|id|is|was)\b\.?{_SEP}){{0,3}}$", re.IGNORECASE)
# A code the digits hang on to: "PO/2026/9876543210", "HDFC-", but not "Priya-9876543210".
_GLUED_CODE = re.compile(r"([A-Za-z0-9][\w./-]*)[-/_]$")
_NOT_A_NUMBER_AFTER = re.compile(
    r"[A-Za-z_]|\.\d{1,2}(?!\d)|[-/][A-Z]{1,4}\b"
    r"|\s?(?:units?|pcs|pieces|nos|seats?|licen[cs]es?|users?|kits?|scanners?|printers?|"
    r"terminals?|devices?|items?)\b", re.IGNORECASE)
_EXTENSION_AFTER = re.compile(r"(?:x|ext)\b|(?:x|ext)\.?\s?\d", re.IGNORECASE)

# --- shapes ---------------------------------------------------------------------------------------

_DIGITS = re.compile(r"\d+")
_JOIN = re.compile("[ \u00a0\u2009\u202f.()\u2010\u2011\u2012\u2013-]{1,3}")
_MAX_GROUPS = 12
# How people group the ten digits of an Indian mobile number.
_MOBILE_GROUPS = frozenset({
    (10,), (5, 5), (3, 3, 4), (4, 3, 3), (3, 4, 3), (4, 6), (6, 4), (3, 7), (7, 3), (2, 8), (8, 2),
    (2, 4, 4), (4, 4, 2), (4, 2, 4), (5, 3, 2), (5, 2, 3), (2, 3, 5), (3, 2, 5), (1,) * 10})
_LANDLINE_TAILS = frozenset({(6,), (7,), (8,), (3, 3), (3, 4), (4, 3), (4, 4), (2, 4), (2, 6)})


@dataclass(frozen=True)
class _Window:
    """Consecutive digit groups ``i..j`` of one chain, with what stands around them."""

    text: str
    spans: tuple[tuple[int, int], ...]

    @property
    def digits(self) -> str:
        raw = "".join(self.text[a:b] for a, b in self.spans)
        return "".join(str(unicodedata.digit(c)) for c in raw)     # Devanagari digits count too

    @property
    def lengths(self) -> tuple[int, ...]:
        return tuple(b - a for a, b in self.spans)

    @property
    def between(self) -> str:
        return self.text[self.spans[0][0]:self.spans[-1][1]]

    @property
    def plus(self) -> bool:
        first = self.spans[0][0]
        return re.search(r"\+[ (]?$", self.text[max(0, first - 2):first]) is not None

    @property
    def start(self) -> int:
        """Where the written number starts, with its "+" and an opening bracket it closes."""
        start = self.spans[0][0]
        if self.plus:
            start = self.text.rindex("+", max(0, start - 2), start)
        if self.text[start - 1:start] == "(" and ")" in self.between.split("(")[0]:
            start -= 1
        return start

    @property
    def end(self) -> int:
        return self.spans[-1][1]

    @property
    def before(self) -> str:
        return re.sub(r"\\[nrt]$", "\n", self.text[max(0, self.start - 60):self.start])

    @property
    def after(self) -> str:
        return self.text[self.end:self.end + 20]


def _core_groups(lengths: tuple[int, ...], prefix: int) -> tuple[int, ...]:
    """Group lengths left after ``prefix`` leading digits (country code, trunk zero)."""
    out = []
    for n in lengths:
        used = min(n, prefix)
        prefix -= used
        if n > used:
            out.append(n - used)
    return tuple(out)


def _luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(map(int, reversed(digits))):
        total += d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2)
    return total % 10 == 0


_D5 = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
       [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
       [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
       [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
       [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P8 = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
       [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
       [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
       [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def _verhoeff(digits: str) -> bool:
    """The checksum of Aadhaar numbers."""
    check = 0
    for i, d in enumerate(map(int, reversed(digits))):
        check = _D5[check][_P8[i % 8][d]]
    return check == 0


def _is_mobile(w: _Window) -> bool:
    digits, n = w.digits, len(w.digits)
    prefix = next((len(p) for p in ("0091", "091", "910", "91", "0", "")
                   if digits.startswith(p) and n - len(p) == 10), None)
    if prefix is None or digits[prefix] not in "6789":
        return False
    groups = _core_groups(w.lengths, prefix)
    if groups not in _MOBILE_GROUPS:
        return False
    # "75000 80000": two round quantities or prices side by side, not somebody's number
    return not (groups == (5, 5) and digits[-7:-5] == "00" and digits.endswith("00"))


def _is_landline(w: _Window) -> bool:
    """STD code and number: 022-2345 6789, (0261) 234 5678, 02223456789."""
    digits = w.digits
    if len(digits) != 11 or digits[0] != "0" or digits[1] not in "12345678":
        return False
    head, *tail = w.lengths
    return not tail or (head in (3, 4, 5) and tuple(tail) in _LANDLINE_TAILS)


def _is_north_american(w: _Window) -> bool:
    return re.fullmatch(r"\(?\d{3}(?:\) ?|-|\.)\d{3}[-.]\d{4}",
                        w.text[w.start:w.end]) is not None


def _is_international(w: _Window) -> bool:
    digits = w.digits
    if not w.plus:
        return False
    if digits.startswith("91"):
        return len(digits) - len("91") - (digits[2:3] == "0") == 10
    if digits.startswith("1"):
        return len(digits) == 11
    return 8 <= len(digits) <= 15 and w.lengths[-1] >= 2


def _is_card(w: _Window) -> bool:
    return (w.lengths in ((16,), (15,), (4, 4, 4, 4), (4, 6, 5)) and w.digits[0] in "3456"
            and _luhn(w.digits))


def _kind(w: _Window) -> PiiKind | None:
    """What the shape and the words around this number make it, before the business-number veto."""
    n, before = len(w.digits), w.before
    if _is_international(w):
        return PiiKind.PHONE
    if n == 12 and _AADHAAR_CUE.search(before):
        return PiiKind.AADHAAR
    if 9 <= n <= 18 and _ACCOUNT_CUE.search(before):
        return PiiKind.ACCOUNT
    if _is_card(w):
        return PiiKind.CARD
    if _is_mobile(w) or _is_landline(w) or _is_north_american(w):
        return PiiKind.PHONE
    if w.lengths == (4, 4, 4) and w.digits[0] in "23456789" and _verhoeff(w.digits):
        return PiiKind.AADHAAR
    if 7 <= n <= 13 and w.lengths[-1] >= 2 and _PHONE_CUE.search(before):
        return PiiKind.PHONE
    return None


def _is_business_number(w: _Window, *, after_identifier: bool) -> bool:
    """Digits that belong to a code or are introduced as one (order, PO, UTR, serial, ...).

    ``after_identifier``: only a separator stands between this number and one just found, as in
    "9876543210/9876543211", so the first number is no reason to call the second one a code."""
    before, after = w.before, w.after
    if _NOT_A_NUMBER_AFTER.match(after) and not _EXTENSION_AFTER.match(after):
        return True
    if before[-1:].isalnum():                          # "PO9876543210", but "Ph9876543210"
        return _PHONE_WORD_GLUED.search(before) is None
    if w.plus or _PHONE_CUE.search(before):
        return False
    if re.search(r"\d\.$", before) or _ID_CUE.search(before):
        return True
    glued = _GLUED_CODE.search(before)
    if glued is None or after_identifier:
        return False
    code = glued.group(1)
    return code.isupper() or any(c.isdigit() for c in code)


def _numbers(text: str, taken: list[tuple[int, int]]) -> list[Identifier]:
    """Judge every run of digit groups, longest window first, left to right."""
    covered = bytearray(len(text))
    for a, b in taken:
        covered[a:b] = b"\x01" * (b - a)
    free = [m.span() for m in _DIGITS.finditer(text) if not any(covered[m.start():m.end()])]
    found: list[Identifier] = []
    i = 0
    while i < len(free):
        last = i
        while (last + 1 < len(free) and last + 1 - i < _MAX_GROUPS
               and _JOIN.fullmatch(text, free[last][1], free[last + 1][0])):
            last += 1
        for j in range(last, i - 1, -1):
            w = _Window(text, tuple(free[i:j + 1]))
            if (kind := _kind(w)) is not None:
                if not _is_business_number(
                        w, after_identifier=bool(found) and found[-1].end == w.start - 1):
                    found.append(Identifier(kind, w.start, w.end))
                i = j                                  # masked or kept, but judged as a whole
                break
        i += 1
    return found


def find_identifiers(text: str) -> list[Identifier]:
    """Every direct identifier in ``text``, in order, never overlapping."""
    found: list[Identifier] = []

    def add(kind: PiiKind, pattern: re.Pattern[str], group: int = 0) -> None:
        found.extend([Identifier(kind, *m.span(group)) for m in pattern.finditer(text)
                      if not any(f.start < m.end(group) and m.start(group) < f.end
                                 for f in found)])

    if "@" in text:
        add(PiiKind.EMAIL, _EMAIL)
        add(PiiKind.UPI, _UPI)
    add(PiiKind.PAN, _PAN, 1)
    add(PiiKind.PAN, _PAN_INTRODUCED, 1)
    taken = [(f.start, f.end) for f in found]
    taken += [m.span() for p in (_PROTECTED, _PAYMENT_REF) for m in p.finditer(text)]
    return sorted([*found, *_numbers(text, taken)], key=lambda f: f.start)


def scrub(value: Any) -> Any:
    """Copy of ``value`` with every identifier inside its strings replaced. For logs and stored
    records, where nobody needs the value back (compare :mod:`app.llm.masking`)."""
    if isinstance(value, Mapping):
        return {k: scrub(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [scrub(v) for v in value]
    if not isinstance(value, str):
        return value
    out, last = [], 0
    for f in find_identifiers(value):
        out += [value[last:f.start], SCRUBBED]
        last = f.end
    return "".join([*out, value[last:]])
