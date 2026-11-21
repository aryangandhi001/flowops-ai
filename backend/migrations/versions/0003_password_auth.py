"""Password authentication for production (owner decision 2026-11-21 21:29: email + password).

Adds to ``users``:

* ``password_hash``: ``scrypt$n$r$p$salt$hash`` (see ``app/core/passwords.py``); NULL means the
  account cannot sign in with a password (seeded demo users, the ``system`` principal).
* ``failed_logins`` / ``locked_until``: lockout after repeated wrong passwords.
* ``token_version``: copied into every access token; bumping it (password change, reset,
  sign-out, deactivation) invalidates every token issued before, so revocation does not wait
  for token expiry.
* ``must_change_password``: set when an admin creates the account or resets its password; the
  API then accepts only ``/me`` and ``/auth/change-password`` until the user picks a new one.
* ``password_changed_at`` and ``last_login_at``: for the admin user list and incident review.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("failed_logins", sa.Integer(), nullable=False,
                                     server_default=sa.text("0")))
    op.add_column("users", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False,
                                     server_default=sa.text("0")))
    op.add_column("users", sa.Column("must_change_password", sa.Boolean(), nullable=False,
                                     server_default=sa.false()))
    op.add_column("users", sa.Column("password_changed_at", sa.DateTime(timezone=True),
                                     nullable=True))
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(op.f("ck_users_failed_logins_nonnegative"), "users",
                               "failed_logins >= 0")
    op.create_check_constraint(op.f("ck_users_token_version_nonnegative"), "users",
                               "token_version >= 0")
    # The system principal acts for event handlers only; it must never hold a password.
    op.create_check_constraint(op.f("ck_users_system_has_no_password"), "users",
                               "role <> 'system' OR password_hash IS NULL")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_system_has_no_password"), "users", type_="check")
    op.drop_constraint(op.f("ck_users_token_version_nonnegative"), "users", type_="check")
    op.drop_constraint(op.f("ck_users_failed_logins_nonnegative"), "users", type_="check")
    for column in ("last_login_at", "password_changed_at", "must_change_password",
                   "token_version", "locked_until", "failed_logins", "password_hash"):
        op.drop_column("users", column)
