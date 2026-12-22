"""Migrations: reversible, and in sync with the ORM models.

* Round trip: upgrade → downgrade → upgrade on a throwaway database. A downgrade that leaves
  objects behind makes the second upgrade fail.
* Drift: Alembic's autogenerate comparison between the migrated schema and the models must be
  empty. If someone edits a model without writing a migration, this fails.
"""

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import alembic_config
from sqlalchemy import Engine, create_engine, inspect, text

from app.core.config import Settings
from app.database.base import Base


@pytest.fixture
def scratch_engine(settings: Settings) -> Iterator[Engine]:
    # Named after the test database, so two checkouts testing at once do not drop each other's.
    scratch_db = f"{settings.db_test_name}_scratch"
    admin_url = settings.database_url(role="owner").set(database="postgres")
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {scratch_db} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {scratch_db}"))
    engine = create_engine(settings.database_url(role="owner").set(database=scratch_db))
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {scratch_db} WITH (FORCE)"))
        admin.dispose()


def _run(engine: Engine, direction: str, revision: str) -> None:
    config = alembic_config()
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        getattr(command, direction)(config, revision)


def _user_objects(engine: Engine) -> dict[str, set[str]]:
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT relkind, relname FROM pg_class "
            "WHERE relnamespace = 'public'::regnamespace AND relname <> 'alembic_version'"
            "  AND relname NOT LIKE 'alembic_version%'")).all()
        functions = set(conn.execute(text(
            "SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace "
            "AND prokind = 'f' AND proname NOT LIKE 'vector%' AND proname NOT LIKE '%vector%'"
        )).scalars())
    kinds: dict[str, set[str]] = {}
    for kind, name in rows:
        kinds.setdefault(kind, set()).add(name)
    kinds["functions"] = functions
    return kinds


def test_upgrade_downgrade_upgrade(scratch_engine: Engine) -> None:
    _run(scratch_engine, "upgrade", "head")
    after_first = _user_objects(scratch_engine)
    # 29 business + 0004 limits, 0005, 0006 (2), 0007 (2), 0008, 0011 enquiries, 0012 demo marker
    assert len(after_first["r"]) == 38

    _run(scratch_engine, "downgrade", "base")
    leftovers = {k: v for k, v in _user_objects(scratch_engine).items() if v}
    assert not leftovers, f"downgrade left objects behind: {leftovers}"

    _run(scratch_engine, "upgrade", "head")
    assert _user_objects(scratch_engine) == after_first


def test_models_and_migrations_do_not_drift(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        context = MigrationContext.configure(conn, opts={
            "compare_type": True,
            "include_object": lambda obj, name, type_, reflected, compare_to:
                not (type_ == "table" and name == "alembic_version"),
        })
        diff = compare_metadata(context, Base.metadata)
    assert diff == [], "models differ from the migrated schema:\n" + "\n".join(map(str, diff))


def test_test_database_is_at_head(owner_engine: Engine) -> None:
    from alembic.script import ScriptDirectory
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    with owner_engine.connect() as conn:
        assert MigrationContext.configure(conn).get_current_revision() == head
    assert "audit_logs" in inspect(owner_engine).get_table_names()
