"""Manual payout mode (Phase 12, gap P2): refunds paid by finance from the bank, recorded by UTR.

``refund_payouts`` holds one row per paid refund: the bank reference (UTR, unique), method, amount,
date and who recorded it. Escalations gain the reason ``payout_overdue`` (an approved refund nobody
has paid within ``FLOWOPS_PAYOUT_OVERDUE_HOURS``). The application role may insert and read rows and update only the
``reference`` column (to correct a mistyped UTR, audited); amounts, dates and the refund link are
immutable, and nothing can be deleted (the app role has no DELETE anywhere).

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "flowops_app_role"
REASONS = ("ambiguous_match", "missing_information", "possible_duplicate",
           "suspected_duplicate_payment", "low_confidence", "llm_output_invalid", "llm_unavailable",
           "tool_failure", "retry_exhausted", "verification_failed", "suspicious_input",
           "event_dead_lettered")


def _reason_check(reasons: Sequence[str]) -> None:
    op.drop_constraint(op.f("ck_escalations_reason_code"), "escalations", type_="check")
    listed = ", ".join(f"'{r}'" for r in reasons)
    op.create_check_constraint(op.f("ck_escalations_reason_code"), "escalations",
                               f"reason_code IN ({listed})")


def upgrade() -> None:
    op.create_table(
        "refund_payouts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("refund_request_id", sa.BigInteger(), nullable=False),
        sa.Column("reference", sa.String(length=32), nullable=False),
        sa.Column("method", sa.Enum("neft", "rtgs", "imps", "upi", "cheque", "other",
                                    name="method", native_enum=False, create_constraint=True),
                  nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("recorded_by", sa.BigInteger(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_refund_payouts_amount_positive")),
        sa.ForeignKeyConstraint(["refund_request_id"], ["refund_requests.id"],
                                name=op.f("fk_refund_payouts_refund_request_id_refund_requests")),
        sa.ForeignKeyConstraint(["recorded_by"], ["users.id"],
                                name=op.f("fk_refund_payouts_recorded_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refund_payouts")),
        sa.UniqueConstraint("refund_request_id",
                            name=op.f("uq_refund_payouts_refund_request_id")),
        sa.UniqueConstraint("reference", name=op.f("uq_refund_payouts_reference")),
    )
    op.execute(f"REVOKE UPDATE ON refund_payouts FROM {APP_ROLE}")
    op.execute(f"GRANT UPDATE (reference) ON refund_payouts TO {APP_ROLE}")
    _reason_check((*REASONS, "payout_overdue"))


def downgrade() -> None:
    # Fails (check violation) if payout_overdue escalations exist: resolve or keep, never delete.
    _reason_check(REASONS)
    op.drop_table("refund_payouts")
