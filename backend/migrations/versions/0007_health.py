"""Heartbeats and alert state (Phase 12, gap P7).

``system_heartbeats``: when the worker and the nightly backup last reported in. The backup job
writes its row as the owner role (deploy/backup.sh); the worker writes its own as the app role.
``system_alerts``: one row per watched condition, whether it is firing and when admins were last
told, so an alert is sent once (and repeated at most every 6 h) and its recovery once.

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "system_heartbeats",
        sa.Column("component", sa.String(length=40), nullable=False),
        sa.Column("last_ok_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),
        sa.PrimaryKeyConstraint("component", name=op.f("pk_system_heartbeats")),
    )
    op.create_table(
        "system_alerts",
        sa.Column("condition", sa.String(length=60), nullable=False),
        sa.Column("firing", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("detail", sa.String(length=500), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),
        sa.PrimaryKeyConstraint("condition", name=op.f("pk_system_alerts")),
    )


def downgrade() -> None:
    op.drop_table("system_alerts")
    op.drop_table("system_heartbeats")
