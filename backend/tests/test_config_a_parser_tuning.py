"""Config A parser: rules added in the 2026-11-18 tuning pass (dev failures only).

Each case is the dev request (or its pattern) that failed before the pass. Held-out scenarios are
never used here.
"""

from decimal import Decimal

import pytest

from app.models.enums import TicketCategory
from app.workflows.config_a.parser import Intent, parse


@pytest.mark.parametrize(("text", "quantity"), [
    ("one of the two POS terminals on ORD-1002 arrived with a dead screen", 1),
    ("one of the three barcode scanners from ORD-1005 was smashed", 1),
    ("Two of the ten scanners delivered on ORD-1001 are dead on arrival", 2),
    ("they're keen on 12 of our POS terminals (HW-POS)", 12),
    ("Give Orion Logistics 30% off 10 FS-STD seats on their opportunity", 10),
])
def test_quantities(text: str, quantity: int) -> None:
    assert parse(text).quantity == quantity


def test_literal_skus_are_recognised() -> None:
    assert parse("New lead: Kaveri Textiles wants 30 FS-STD licences.").product_skus == ("FS-STD",)
    assert parse("Lead: 5 HW-PRN for Acme").product_skus == ("HW-PRN",)


@pytest.mark.parametrize(("text", "company"), [
    ("Had a call with Meridian Hotels today, they're keen on 12 of our POS terminals (HW-POS) "
     "for their restaurants. Can you log it?", "Meridian Hotels"),
    ("Sunrise Bakers asked about FlowSuite Enterprise (FS-ENT). No numbers yet.", "Sunrise Bakers"),
    ("Reminder: please log Kaveri Textiles as a lead, 30 seats of FS-STD.", "Kaveri Textiles"),
])
def test_more_lead_phrasings(text: str, company: str) -> None:
    p = parse(text)
    assert p.intent == Intent.NEW_LEAD
    assert p.company_name == company


def test_late_delivery_wording() -> None:
    p = parse("Sahyadri Pharma is chasing order ORD-1006: the onboarding package still has not "
              "been delivered and they are upset about the delay.")
    assert p.intent == Intent.DELIVERY_ISSUE
    assert p.category == TicketCategory.LATE_DELIVERY


def test_quote_request() -> None:
    p = parse("Orion Logistics wants 10 FS-STD seats on their open opportunity; offer them 15% "
              "off and send the quote.")
    assert p.intent == Intent.QUOTE
    assert (p.product_skus, p.quantity, p.discount_pct) == (("FS-STD",), 10, Decimal("15"))


def test_accepting_an_existing_quote_is_not_a_new_quote() -> None:
    assert parse("Vistara accepted quote QT-1001; book the order.").intent == Intent.ACCEPT_QUOTE


def test_record_payment_is_not_matching() -> None:
    p = parse("Record a bank transfer from Bharat Retail Solutions (CUST-1002): ₹56,200.00 "
              "received today, reference KOTAK-NEFT-41999, memo 'INV-1004 final'.")
    assert p.intent == Intent.RECORD_PAYMENT
    assert p.payment_references == ("KOTAK-NEFT-41999",)
    assert p.amounts == (Decimal("56200.00"),)
    assert parse("Please match payment SBI-NEFT-77410.").intent == Intent.MATCH_PAYMENT


def test_reconcile_and_standalone_credit_note() -> None:
    assert parse("Run a reconciliation check on invoice INV-1004.").intent == Intent.RECONCILE
    p = parse("Issue a goodwill credit note of ₹3,000 on INV-1002 for ABC Technologies "
              "(delayed installation).")
    assert p.intent == Intent.CREDIT_NOTE            # "delayed" does not make it a late delivery
    assert p.amounts == (Decimal("3000"),)


def test_a_credit_note_for_a_damaged_order_stays_a_support_request() -> None:
    p = parse("ABC Technologies: one POS terminal on ORD-1002 is cracked; issue a credit note of "
              "₹44,840.")
    assert p.intent == Intent.DELIVERY_ISSUE
