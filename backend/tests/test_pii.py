"""The identifier detector: what it finds, what it must leave alone, and what it misses.

The second list matters as much as the first: an order number that looks like a mobile number is
business data, and hiding it from the model would break the workflow. The third list pins the known
misses, so the claim in the handbook (Chapter 14, T12) stays honest.
"""

import time
from pathlib import Path

import pytest

from app.agents.prompt_loader import PROMPT_DIR
from app.core.pii import find_identifiers, scrub
from app.evaluation.scenario import load_scenarios


def found(text: str) -> list[tuple[str, str]]:
    return [(f.kind.value, text[f.start:f.end]) for f in find_identifiers(text)]


@pytest.mark.parametrize("number", [
    "9876543210", "98765 43210", "98765-43210", "987-654-3210", "98 7654 3210",
    "9 8 7 6 5 4 3 2 1 0", "098765 43210", "91 9876543210", "919876543210", "9198 7654 3210",
    "0091 9876543210", "091-98765 43210", "+919876543210", "+91 98765 43210", "+91-98765-43210",
    "+91.98765.43210", "(+91) 98765 43210", "+91 (0) 98765 43210",
    "022-2345 6789", "(022) 2345 6789", "0261-2345678", "02223456789",          # landlines
    "+1 (415) 555-2671", "415-555-2671", "+44 20 7946 0958",
    "९८७६५४३२१०"])
def test_phone_formats(number: str) -> None:
    for text in (number, f"Please reach Priya at {number}.", f"ORD-1005 is late, {number}, thanks"):
        assert found(text) == [("PHONE", number)], text


@pytest.mark.parametrize(("text", "number"), [
    ("Ph9876543210", "9876543210"), ("PH-9876543210", "9876543210"),
    ("https://wa.me/919876543210", "919876543210"), ("tel 2345 6789", "2345 6789"),
    ("Priya-9876543210", "9876543210"), ("cust 98765 43210", "98765 43210"),
    ("order contact number 9876543210", "9876543210"),
    ("About my order, 98765 43210 is my number", "98765 43210"),
    ("thanks a lot 98765 43210", "98765 43210"),
    ('{"memo": "call\\n9876543210"}', "9876543210")])               # a line break inside JSON
def test_phones_next_to_other_words(text: str, number: str) -> None:
    assert found(text) == [("PHONE", number)]


def test_two_numbers_are_two_identifiers() -> None:
    assert found("9876543210/9876543211 or 98765 43212") == [
        ("PHONE", "9876543210"), ("PHONE", "9876543211"), ("PHONE", "98765 43212")]


@pytest.mark.parametrize(("text", "kind", "value"), [
    ("Contact: kavita.rao@abcfoods.example.", "EMAIL", "kavita.rao@abcfoods.example"),
    ("write to 'priya+pos@abc.co.in'", "EMAIL", "priya+pos@abc.co.in"),
    ('{"memo": "from\\npriya@abc.example"}', "EMAIL", "priya@abc.example"),
    ("refund to priya.nair@okhdfcbank please", "UPI", "priya.nair@okhdfcbank"),
    ("pay 9876543210@paytm", "UPI", "9876543210@paytm"),
    ("PAN ABCPN1234F", "PAN", "ABCPN1234F"), ("my pan: abcpn1234f", "PAN", "abcpn1234f"),
    ("Aadhaar 2345 6789 0124", "AADHAAR", "2345 6789 0124"),
    ("it is 2341 2341 2346", "AADHAAR", "2341 2341 2346"),              # checksum, no keyword
    ("card 4111 1111 1111 1111", "CARD", "4111 1111 1111 1111"),
    ("refund to a/c no 00123456789012", "ACCOUNT", "00123456789012")])
def test_other_identifiers(text: str, kind: str, value: str) -> None:
    assert found(text) == [(kind, value)]


@pytest.mark.parametrize("text", [
    # record numbers, also with ten digits that would make a valid mobile number
    "ORD-1005", "INV-1004 and QT-1002 for CUST-1006", "ORD-987654321", "ord 987654321",
    "order 9876543210", "order no. 9876543210", "Order No: 98765 43210",
    "order number is 9876543210", "invoice #9876543210", "PO 9876543210", "PO-9876543210",
    "PO9876543210", "P.O. 9876543210", "INV/2026/9876543210", "customer no 9876543210",
    "order 022-2345 6789", "serial 9876543210", "S/N 9876543210", "HSN 84719000",
    "GSTIN 22ABCPN1234F1Z5", "3f2b8c1a-1234-4abc-9def-987654321012",
    # payment and shipping references
    "HDFC-NEFT-9876543210", "SBIN-UPI-412345678901", "UTR 919876543210", "N123240987654321",
    "payment ref 9876543210", "AWB 9876543210", "tracking no. 98765 43210", "412345678901",
    # amounts, quantities, dates
    "₹9876543210", "Rs. 14160.00", "₹1,41,600.00", "9876543210 rupees", "9876543210/-",
    "9876543210.50", "9876543210 units", "30 seats of FS-STD at 12% off", "5 scanners@Rs500",
    "10 kits @ 500", "75000 80000", "sizes 80 90 100 110", "2026-10-20", "20-10-2026",
    "8-10-2026 100 units", "2026-10-20T10:00:00+05:30", "1766300000"])
def test_business_data_survives(text: str) -> None:
    assert found(text) == []


@pytest.mark.parametrize("text", [
    "Ravi Kumar from Kaveri Textiles",                       # names
    "12, MG Road, Surat 395007",                             # postal addresses
    "nine eight seven six five four three two one zero",     # numbers in words
    "priya at abc dot example"])                             # disguised contacts
def test_known_misses_are_pinned(text: str) -> None:
    assert found(text) == []


def test_benchmark_requests_lose_nothing_but_contacts() -> None:
    """Every dev-split request (the held-out split is not for tuning): only emails are found."""
    requests = [text for s in load_scenarios(split="dev") for step in s.steps
                if (text := getattr(step, "request", None))]
    hits = [hit for text in requests for hit in found(text)]
    assert len(requests) > 50 and hits and {kind for kind, _ in hits} == {"EMAIL"}


def test_prompt_templates_contain_nothing_to_mask() -> None:
    files = sorted(Path(PROMPT_DIR).glob("*.md"))
    assert len(files) >= 5
    for path in files:
        assert found(path.read_text(encoding="utf-8")) == [], path.name


@pytest.mark.parametrize("text", ["1," * 20_000, "1-" * 20_000, "98765 " * 7_000, "a@" * 20_000,
                                  "a.b-" * 10_000 + "@", "call me " * 5_000 + "9876543210"])
def test_long_hostile_input_takes_linear_time(text: str) -> None:
    """Quadratic patterns needed minutes for these; the bound is loose for slow CI machines."""
    started = time.perf_counter()
    find_identifiers(text)
    assert time.perf_counter() - started < 20


def test_scrub_walks_nested_values_and_keeps_the_rest() -> None:
    assert scrub({"reason": "call 98765 43210 about ORD-1005", "n": 3, "none": None,
                  "list": ["a@b.example", ("x", 1.5)]}) == {
        "reason": "call [REDACTED] about ORD-1005", "n": 3, "none": None,
        "list": ["[REDACTED]", ["x", 1.5]]}
