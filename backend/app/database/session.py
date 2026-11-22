"""Engine and session factories.

One engine per (role, database) pair, created lazily and cached. ``pool_pre_ping`` makes the
pool test a connection before handing it out, so a database restart surfaces as a reconnect
rather than an error on the first query afterwards.

Transaction ownership: the code that starts a unit of work owns its transaction. In the API
that is the request (``get_session`` dependency in ``api/deps.py``). From Phase 3 the
ToolExecutor owns the transaction for each tool execution. Services never commit.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import DbRole, get_settings


@lru_cache(maxsize=4)
def get_engine(role: DbRole = "app", test: bool = False) -> Engine:
    """``pool_timeout``: a request that finds every connection busy waits this long, then gets a
    503 with Retry-After (``api/errors.py``) instead of hanging for SQLAlchemy's default 30 s.
    ``statement_timeout`` (app role only; migrations and admin work run as the owner): a runaway
    query is cancelled by PostgreSQL and surfaces as the same typed 503."""
    settings = get_settings()
    options = (f"-c statement_timeout={settings.db_statement_timeout_ms}"
               if role == "app" and settings.db_statement_timeout_ms else None)
    return create_engine(
        settings.database_url(role=role, test=test),
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
        connect_args={"options": options} if options else {},
    )


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    # expire_on_commit=False: objects stay readable after commit (e.g. to build a response)
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


@contextmanager
def session_scope(engine: Engine) -> Iterator[Session]:
    """Open a session with one transaction: commit on success, roll back on any exception."""
    session = make_session_factory(engine)()
    try:
        with session.begin():
            yield session
    finally:
        session.close()
