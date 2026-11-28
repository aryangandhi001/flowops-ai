"""Opening balances (Phase 13, P1 remainder): invoices still open in the accounting software
(Tally, Zoho) when a business starts using FlowOps.

``invoices.kind``: ``order`` (every existing invoice) or ``opening_balance``. ``order_id`` becomes
nullable, and a CHECK keeps it NULL exactly for opening balances. ``external_number``: the
accounting software's invoice number, unique when present. An opening balance is imported for the
amount still to collect (what the accounting software already received stays there), so it
starts unpaid and every FlowOps invariant about payments and allocations holds unchanged.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("kind", sa.String(length=15),
                                        server_default="order", nullable=False))
    op.create_check_constraint(op.f("ck_invoices_kind"), "invoices",
                               "kind IN ('order', 'opening_balance')")
    op.add_column("invoices", sa.Column("external_number", sa.String(length=40), nullable=True))
    op.alter_column("invoices", "order_id", existing_type=sa.BigInteger(), nullable=True)
    op.create_check_constraint(op.f("ck_invoices_kind_matches_order"), "invoices",
                               "(kind = 'order') = (order_id IS NOT NULL)")
    op.create_index("uq_invoices_external_number", "invoices", ["external_number"], unique=True,
                    postgresql_where=sa.text("external_number IS NOT NULL"))


def downgrade() -> None:
    # Fails while opening balances exist (order_id would have to be NOT NULL): keep, never delete.
    op.drop_index("uq_invoices_external_number", table_name="invoices")
    op.drop_constraint(op.f("ck_invoices_kind_matches_order"), "invoices", type_="check")
    op.alter_column("invoices", "order_id", existing_type=sa.BigInteger(), nullable=False)
    op.drop_column("invoices", "external_number")
    op.drop_constraint(op.f("ck_invoices_kind"), "invoices", type_="check")
    op.drop_column("invoices", "kind")
