"""The Config C checkpointer: LangGraph's PostgresSaver in the ``langgraph`` schema (ADR-0003).

A checkpoint is *resumption state*: where the graph stopped and the small JSON state it carried.
It is not the source of truth; the business tables are, and every node re-reads them. Keeping
the checkpoint tables in their own schema keeps them out of the business schema's privilege and
drift tests and makes the boundary visible in psql (``\\dt langgraph.*``).

Setup (owner role; idempotent, versioned by LangGraph's own ``checkpoint_migrations`` table):

    python -m app.workflows.config_c.checkpoint --setup [--test]
"""

import argparse
from typing import Any

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy.engine import URL

from app.core.config import DbRole, Settings, get_settings

SCHEMA = "langgraph"


def conninfo(settings: Settings, *, role: DbRole = "app", test: bool = False) -> str:
    url: URL = settings.database_url(role=role, test=test).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


# What PostgresSaver requires of its connections (autocommit, dict rows, no prepared statements
# for poolers), plus the schema. search_path makes its unqualified table names land in SCHEMA.
CONNECTION_KWARGS: dict[str, Any] = {
    "autocommit": True, "prepare_threshold": 0, "row_factory": dict_row,
    "options": f"-c search_path={SCHEMA}",
}


def make_checkpointer(settings: Settings | None = None, *, test: bool = False,
                      max_size: int = 4) -> tuple[PostgresSaver, ConnectionPool[Any]]:
    """A saver on a small pool as the application role. Close the pool when done."""
    settings = settings or get_settings()
    pool: ConnectionPool[Any] = ConnectionPool(conninfo(settings, test=test), min_size=1,
                                               max_size=max_size, kwargs=CONNECTION_KWARGS,
                                               open=True)
    return PostgresSaver(pool, serde=strict_serde()), pool


def strict_serde() -> JsonPlusSerializer:
    """Checkpoint serializer that reconstructs only LangGraph's built-in safe types.

    LangGraph's default is permissive: checkpoint data may name any importable Python type,
    which is imported and called on load, so write access to the checkpoint tables would mean
    code execution. Graph state here holds only JSON-like values, so nothing else is needed;
    an unexpected type comes back as raw data with a warning (the tests fail on that warning).
    """
    return JsonPlusSerializer(allowed_msgpack_modules=None)


def setup(settings: Settings | None = None, *, test: bool = False) -> None:
    """Create or upgrade the checkpoint tables, as the owner (the app role cannot run DDL)."""
    settings = settings or get_settings()
    import psycopg

    with psycopg.connect(conninfo(settings, role="owner", test=test),
                         **CONNECTION_KWARGS) as conn:
        PostgresSaver(conn).setup()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--setup", action="store_true", required=True)
    parser.add_argument("--test", action="store_true", help="use the test database")
    args = parser.parse_args()
    setup(test=args.test)
    print(f"checkpoint tables ready in schema {SCHEMA}"
          f" ({'test' if args.test else 'dev'} database)")


if __name__ == "__main__":
    main()
