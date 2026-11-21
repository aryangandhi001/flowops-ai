"""Shared test fixtures.

Isolation strategy
------------------
* Once per test session: the test database's schema is dropped, rebuilt with the real Alembic
  migration (so tests exercise the same DDL as production) and seeded with the base world.
* Per test: a connection opens an outer transaction and the ORM session joins it using
  savepoints. Whatever the test does (including "commits" inside the code under test) is rolled
  back when the test ends. Tests cannot see each other's data and need no cleanup, which matters
  here because the application role has no DELETE privilege.

Tests connect as the **application role** by default, so privilege boundaries are tested too.
"""

import os

# Must be set before any application module reads settings (they are cached on first use).
os.environ["FLOWOPS_ENV"] = "test"
# The suite makes hundreds of requests as the same seeded users within seconds; limits are
# switched on explicitly by test_rate_limit.py.
os.environ.setdefault("FLOWOPS_RATE_LIMIT_ENABLED", "false")

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_session, get_unit_session
from app.core.config import REPO_ROOT, Settings, get_settings
from app.database.session import get_engine, session_scope
from app.evaluation.sandbox import Sandbox
from app.main import create_app
from app.seed.loader import seed_database
from app.workflows.config_c.checkpoint import setup as checkpoint_setup


def alembic_config() -> Config:
    return Config(str(REPO_ROOT / "alembic.ini"))


def reset_schema(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("DROP SCHEMA IF EXISTS langgraph CASCADE"))   # Config C checkpoints
        conn.execute(text("CREATE SCHEMA public"))


def migrate(engine: Engine, revision: str = "head") -> None:
    config = alembic_config()
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, revision)


@pytest.fixture(scope="session")
def settings() -> Settings:
    return get_settings()


@pytest.fixture(scope="session")
def owner_engine() -> Engine:
    return get_engine("owner", test=True)


@pytest.fixture(scope="session")
def app_engine() -> Engine:
    return get_engine("app", test=True)


@pytest.fixture(scope="session", autouse=True)
def _database(owner_engine: Engine) -> None:
    """Fresh, migrated, seeded test database for the whole session."""
    reset_schema(owner_engine)
    migrate(owner_engine)
    checkpoint_setup(test=True)
    with session_scope(owner_engine) as session:
        seed_database(session)


def _transactional_session(engine: Engine) -> Iterator[Session]:
    connection = engine.connect()
    outer = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint",
                      expire_on_commit=False, autoflush=False)
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def db(app_engine: Engine) -> Iterator[Session]:
    """Session as the application role; everything is rolled back after the test."""
    yield from _transactional_session(app_engine)


@pytest.fixture
def owner_db(owner_engine: Engine) -> Iterator[Session]:
    """Session as the owner role (for testing what even the owner cannot do)."""
    yield from _transactional_session(owner_engine)


@pytest.fixture
def client(db: Session, settings: Settings) -> Iterator[TestClient]:
    """API client whose requests share the test's rolled-back transaction."""
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_unit_session] = lambda: db
    with TestClient(app) as test_client:
        yield test_client


@contextmanager
def violates(session: Session, constraint: str) -> Iterator[None]:
    """Assert that the block is rejected by exactly the named database constraint.

    Checking the constraint *name* matters: without it, a test could pass because some unrelated
    constraint happened to fire, and the constraint under test might not exist at all.
    The savepoint keeps the session usable after the expected failure.
    """
    with pytest.raises(IntegrityError) as caught, session.begin_nested():
        yield
        session.flush()
    actual = caught.value.orig.diag.constraint_name  # type: ignore[union-attr]
    assert actual == constraint, f"rejected by {actual!r}, expected {constraint!r}"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """``live_llm`` tests call a real model: run them only when selected with ``-m live_llm``."""
    if "live_llm" in (config.getoption("markexpr", "") or ""):
        return
    skip = pytest.mark.skip(reason="calls a real LLM; select with -m live_llm")
    for item in items:
        if "live_llm" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def bench_sandbox() -> Iterator[Sandbox]:
    """FlowOps-Bench sandbox with its own template (prefix differs from the CLI's), so tests never
    touch a benchmark run's databases. The template is kept between sessions while its
    fingerprint holds; per-run copies are always dropped."""
    sandbox = Sandbox(prefix="flowops_benchtest")
    sandbox.ensure_template()
    yield sandbox
    assert sandbox.leftovers() == [], "a scenario-run database was not dropped"
