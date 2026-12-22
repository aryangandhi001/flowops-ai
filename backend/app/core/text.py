"""Text normalization shared by seeding and (Phase 3) duplicate detection."""

import re

# A catalog SKU: upper-case letters, digits, '.', '_' and '-', starting with a letter or digit, at
# most 40 characters (``products.sku``). Real catalogs use codes like "SCN-2000-BLK" or "A4.80GSM";
# the demo catalog's "HW-SCN" shape is one case of it.
SKU_PATTERN = r"^[A-Z0-9][A-Z0-9._-]{1,39}$"

# Legal-form suffixes that do not distinguish one company from another.
_LEGAL_SUFFIXES = {
    "pvt", "private", "ltd", "limited", "llp", "inc", "incorporated", "llc", "corp",
    "corporation", "plc", "co",
}
# Characters that never belong in typed text: control characters (tab and newline are handled by the
# callers) and the Unicode direction overrides that can make text read differently from what it is.
# Zero-width joiners stay: Indian scripts need them.
_UNSAFE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e"
                     "\u2066-\u2069\ufeff]")
_NON_ALNUM = re.compile(r"[^a-z0-9 ]+")
_SPACES = re.compile(r"\s+")


def normalize_company_name(name: str) -> str:
    """Canonical key for exact-duplicate detection.

    ``"ABC Technologies Pvt. Ltd."`` → ``"abc technologies"``. Only *trailing* legal suffixes are
    removed, so "Co-operative Bank" keeps its words. Words that do distinguish companies
    ("Technologies" vs "Foods") are kept: "ABC Technologies" and "ABC Foods" stay different keys
    and are caught, if at all, by the separate fuzzy (trigram) possible-duplicate check.
    """
    lowered = name.lower().replace("&", " and ")
    cleaned = _SPACES.sub(" ", _NON_ALNUM.sub(" ", lowered)).strip()
    tokens = cleaned.split(" ")
    while len(tokens) > 1 and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def clean_line(value: str) -> str:
    """One line of untrusted text: unsafe characters removed, whitespace collapsed."""
    return _SPACES.sub(" ", _UNSAFE.sub("", value)).strip()


def clean_text(value: str) -> str:
    """Untrusted multi-line text: unsafe characters removed, line breaks kept (at most two)."""
    text = _UNSAFE.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()
