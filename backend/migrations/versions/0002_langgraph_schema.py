"""LangGraph checkpoint schema (ADR-0003, Phase 5).

Creates the ``langgraph`` schema that holds the Config C checkpointer's tables, apart from the
business tables in ``public``. The tables themselves are created by LangGraph's own versioned
setup (``PostgresSaver.setup()``, run as the owner by ``python -m
app.workflows.config_c.checkpoint --setup``), because their layout belongs to the library
version, not to this schema history.

The application role may read, insert and update checkpoints (the saver upserts) but not delete
them, like every other table: an old checkpoint is evidence of how a run paused and resumed.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "flowops_app_role"
SCHEMA = "langgraph"


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA {SCHEMA}")
    op.execute(f"GRANT USAGE ON SCHEMA {SCHEMA} TO {APP_ROLE}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} "
               f"GRANT SELECT, INSERT, UPDATE ON TABLES TO {APP_ROLE}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} "
               f"GRANT USAGE, SELECT ON SEQUENCES TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} "
               f"REVOKE SELECT, INSERT, UPDATE ON TABLES FROM {APP_ROLE}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} "
               f"REVOKE USAGE, SELECT ON SEQUENCES FROM {APP_ROLE}")
    op.execute(f"DROP SCHEMA {SCHEMA} CASCADE")
