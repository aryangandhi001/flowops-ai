"""Rate-limit counters (fixed windows), shared by every API worker and kept across restarts.

One row per key (``login:ip:203.0.113.7``, ``write:user:42``...). An upsert either increments the
count in the current window or starts a new window at 1, so the table holds one small row per
active client instead of one row per request. The application role may insert and update rows
(it has no DELETE anywhere); ``deploy/backup.sh`` prunes rows idle for a day as the owner.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_buckets",
        sa.Column("key", sa.String(length=160), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.CheckConstraint("count >= 1", name=op.f("ck_rate_limit_buckets_count_positive")),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_rate_limit_buckets")),
    )


def downgrade() -> None:
    op.drop_table("rate_limit_buckets")
