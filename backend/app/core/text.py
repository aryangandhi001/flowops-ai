"""Text normalization shared by seeding and (Phase 3) duplicate detection."""

import re

# Legal-form suffixes that do not distinguish one company from another.
_LEGAL_SUFFIXES = {
    "pvt", "private", "ltd", "limited", "llp", "inc", "incorporated", "llc", "corp",
    "corporation", "plc", "co",
}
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
