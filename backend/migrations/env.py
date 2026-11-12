"""Alembic environment.

URL resolution, in order:
1. A connection passed programmatically via ``config.attributes["connection"]`` (used by tests).
2. ``alembic -x test=1 ...`` → the test database, owner role.
3. Default → the development database, owner role.
"""

from alembic import context
from sqlalchemy import Connection, create_engine

import app.models  # noqa: F401  (registers all tables on Base.metadata)
from app.core.config import get_settings
from app.database.base import Base

target_metadata = Base.metadata

# Tables owned by libraries (LangGraph's checkpointer creates its own) are not ours to migrate.
LIBRARY_TABLES = {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}


def include_object(obj, name, type_, reflected, compare_to):  # type: ignore[no-untyped-def]
    return not (type_ == "table" and name in LIBRARY_TABLES)


def _configure_and_run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = context.config.attributes.get("connection")
    if connection is not None:
        _configure_and_run(connection)
        return
    use_test = context.get_x_argument(as_dictionary=True).get("test") == "1"
    url = get_settings().database_url(role="owner", test=use_test)
    engine = create_engine(url)
    with engine.connect() as conn:
        _configure_and_run(conn)
    engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline (SQL script) mode is not supported; run migrations online.")
run_migrations_online()
