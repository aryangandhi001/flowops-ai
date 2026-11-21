"""The seed loader loads the whole base world, is idempotent, and leaves sequences usable."""

import factories as f
import yaml
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import BusinessPolicy, Company, Invoice, Order
from app.seed.loader import DEFAULT_WORLD_PATH, NUMBER_SEQUENCES, seed_database

WORLD = yaml.safe_load(DEFAULT_WORLD_PATH.read_text(encoding="utf-8"))

# fixture section → table
SECTION_TABLES = {
    "users": "users", "products": "products", "companies": "companies", "contacts": "contacts",
    "customers": "customers", "leads": "leads", "opportunities": "opportunities",
    "quotes": "quotes", "orders": "orders", "invoices": "invoices", "payments": "payments",
    "tickets": "support_tickets",
}


def _counts(s: Session) -> dict[str, int]:
    tables = [*SECTION_TABLES.values(), "business_policies", "order_lines", "quote_lines",
              "payment_allocations"]
    return {t: s.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in tables}


def test_every_fixture_row_was_loaded(db: Session) -> None:
    counts = _counts(db)
    for section, table in SECTION_TABLES.items():
        assert counts[table] == len(WORLD[section]), table
    assert counts["business_policies"] == 14
    assert counts["order_lines"] == sum(len(o["lines"]) for o in WORLD["orders"])
    assert counts["payment_allocations"] == sum(len(p["allocations"]) for p in WORLD["payments"])


def test_second_run_changes_nothing(owner_db: Session) -> None:
    before = _counts(owner_db)
    assert seed_database(owner_db) == {}
    assert _counts(owner_db) == before


def test_next_generated_numbers_follow_the_seeded_ones(owner_db: Session) -> None:
    """The next generated number follows both the seeded rows and every number issued before.
    (On a fresh database that is exactly seeded max + 1: ORD-1007, INV-1009; the benchmark
    sandbox tests pin that. The shared test database has issued more already.)"""
    seed_database(owner_db)
    issued = {seq: owner_db.execute(text(f"SELECT last_value FROM {seq}")).scalar_one()
              for seq in ("order_number_seq", "invoice_number_seq")}
    order = f.make_order(owner_db)
    number = int(order.order_number.split("-")[1])
    assert number > 1000 + len(WORLD["orders"]) and number == issued["order_number_seq"] + 1
    invoice = f.make_invoice(owner_db, order_id=order.id)
    assert int(invoice.invoice_number.split("-")[1]) == max(1008,
                                                            issued["invoice_number_seq"]) + 1


def test_unseeded_sequences_start_at_1001(owner_db: Session) -> None:
    seed_database(owner_db)
    for sequence, (table, _column) in NUMBER_SEQUENCES.items():
        if owner_db.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0:
            # setval(seq, 1000) → last_value 1000, is_called → the next nextval() returns 1001.
            # In the shared test database other tests have already drawn numbers (sequences do
            # not roll back), so the value may be higher; it must never be lower.
            row = owner_db.execute(text(f"SELECT last_value, is_called FROM {sequence}")).one()
            assert row.last_value >= 1000 and row.is_called, sequence


def test_reseeding_never_moves_a_number_sequence_backwards(owner_db: Session) -> None:
    """Regression (2026-11-22, found by the entry-point tests): re-running the seed reset each
    sequence to the table's maximum, so numbers drawn by rolled-back transactions were issued
    again. A refund number is the gateway payout's idempotency key, and a payout can commit at
    the gateway while our transaction rolls back; reissuing the number made the gateway replay
    that old payout for a different refund."""
    seed_database(owner_db)
    before = {}
    for sequence in NUMBER_SEQUENCES:
        for _ in range(3):        # numbers drawn by transactions that then rolled back
            owner_db.execute(text(f"SELECT nextval('{sequence}')"))
        before[sequence] = owner_db.execute(text(f"SELECT last_value FROM {sequence}")
                                            ).scalar_one()
    seed_database(owner_db)       # a re-run (make seed, a container restart)
    for sequence, value in before.items():
        after = owner_db.execute(text(f"SELECT last_value FROM {sequence}")).scalar_one()
        assert after >= value, f"{sequence} moved back from {value} to {after}"


def test_derived_values_are_computed_not_copied(db: Session) -> None:
    # Invoices bill exactly what their order states.
    mismatched = db.scalar(select(func.count()).select_from(Invoice).join(Order).where(
        (Invoice.total_amount != Order.total_amount) | (Invoice.subtotal != Order.subtotal)))
    assert mismatched == 0
    # normalized_name comes from core.text, so "Pvt. Ltd." style suffixes are gone.
    names = db.scalars(select(Company.normalized_name)).all()
    assert all(n == n.lower() and not n.endswith((" ltd", " pvt")) for n in names)
    # Every policy key is active at version 1.
    versions = db.execute(select(BusinessPolicy.version, BusinessPolicy.is_active)).all()
    assert set(versions) == {(1, True)}
