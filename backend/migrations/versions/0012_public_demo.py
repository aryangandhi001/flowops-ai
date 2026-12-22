"""Public demo (Phase 14): the ``guest`` role and the marker that allows a database to be reset.

``demo_install`` has one row when, and only when, this database was marked as a demo while it was
still empty (``python -m app.demo sync``, run as the owner). The scheduled reset deletes business
records, so it refuses to run without that row, whatever the settings say. The application role
may read the marker but never write it: no bug or stolen session in the API can create it.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "flowops_app_role"
STAFF = ("sales_rep", "sales_manager", "support_agent", "finance_analyst", "finance_manager",
         "admin", "system")
ROLE_COLUMNS = (("users", "role"), ("approval_requests", "required_role"),
                ("escalations", "assigned_role"))


def _allow(roles: tuple[str, ...]) -> None:
    listed = ", ".join(f"'{r}'" for r in roles)
    for table, column in ROLE_COLUMNS:
        name = op.f(f"ck_{table}_{column}")
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"{column} IN ({listed})")


def upgrade() -> None:
    _allow((*STAFF, "guest"))
    op.create_check_constraint(op.f("ck_users_guest_has_no_password"), "users",
                               "role <> 'guest' OR password_hash IS NULL")
    op.create_table(
        "demo_install",
        sa.Column("name", sa.String(length=20), nullable=False),
        sa.Column("marked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_reset_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resets", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_demo_install")),
    )
    op.execute(f"REVOKE INSERT, UPDATE ON demo_install FROM {APP_ROLE}")


def downgrade() -> None:
    op.drop_table("demo_install")
    op.drop_constraint(op.f("ck_users_guest_has_no_password"), "users", type_="check")
    _allow(STAFF)      # fails if guest accounts exist: reset or remove the demo first
