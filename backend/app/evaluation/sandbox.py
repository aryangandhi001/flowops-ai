"""One fresh database per scenario-run (docs/architecture/06-benchmark-design.md §7, rule 1).

The initial state is restored by copying a **template database** (``CREATE DATABASE … TEMPLATE``),
not by ``TRUNCATE``: the audit-log trigger blocks ``TRUNCATE`` on ``audit_logs`` for every role, by
design, and rolled-back transactions cannot hold a run that commits (every config commits per step).

The template is migrated, has the Config C checkpoint tables, the seeded base world and the
ingested policy prose. It is rebuilt only when its fingerprint changes: the migration files, the
fixture, the policies and the policy documents are hashed and the hash is stored as the template
database's comment. Copying a ~10 MB template takes a fraction of a second.

All connections use ``NullPool``: a pooled idle connection would block ``DROP DATABASE`` (and
block the template from being copied), and a scenario-run lives for seconds anyway.
"""

import hashlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import REPO_ROOT, DbRole, Settings, get_settings
from app.evaluation.scenario import Override, Scenario

FINGERPRINT_SOURCES = (
    "backend/migrations/versions", "benchmark/datasets/fixtures", "config/policies.yaml",
    "benchmark/datasets/policy_docs", "backend/app/seed/loader.py",
)
# Tables with a business number column, and the id-bearing tables the grader compares against the
# initial state ("new" rows). Fixed lists: override SQL is built only from these names.
OVERRIDE_TABLES = frozenset({"orders", "invoices", "customers", "payments", "quotes", "leads",
                             "products", "support_tickets", "users"})
BASELINE_TABLES = ("companies", "contacts", "leads", "opportunities", "quotes", "orders",
                   "support_tickets", "invoices", "payments", "payment_allocations",
                   "credit_notes", "refund_requests", "escalations", "tool_executions",
                   "domain_events", "audit_logs")


def fingerprint() -> str:
    h = hashlib.sha256()
    for rel in FINGERPRINT_SOURCES:
        path = REPO_ROOT / rel
        files = sorted(p for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts) \
            if path.is_dir() else [path]
        for f in files:
            h.update(f.relative_to(REPO_ROOT).as_posix().encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:16]


@dataclass
class RunDatabase:
    """A scenario-run's private database: engines for both roles and the settings that point at
    it (for the Config C checkpointer). ``baseline`` holds max(id) per table after the initial
    state is applied, so the grader can tell created rows from seeded ones."""

    name: str
    settings: Settings
    app: Engine
    owner: Engine
    baseline: dict[str, int] = field(default_factory=dict)

    def session(self, role: DbRole = "app") -> Session:
        return Session(bind=self.app if role == "app" else self.owner, expire_on_commit=False,
                       autoflush=False)


def _engine(settings: Settings, role: DbRole) -> Engine:
    return create_engine(settings.database_url(role=role), poolclass=NullPool)


class Sandbox:
    """Builds the template once and hands out throw-away copies of it."""

    def __init__(self, settings: Settings | None = None, *, prefix: str = "flowops_bench") -> None:
        self.base = settings or get_settings()
        self.template = f"{prefix}_tpl"
        self.prefix = prefix
        self._admin = create_engine(self.base.database_url(role="owner").set(database="postgres"),
                                    poolclass=NullPool, isolation_level="AUTOCOMMIT")
        self._counter = 0

    def _settings_for(self, db: str) -> Settings:
        return self.base.model_copy(update={"db_name": db, "env": "dev"})

    def _exec(self, sql: str, **params: Any) -> Any:
        with self._admin.connect() as conn:
            return conn.execute(text(sql), params)

    def _exists(self, db: str) -> bool:
        return bool(self._exec("SELECT 1 FROM pg_database WHERE datname = :d", d=db).scalar())

    def _comment(self, db: str) -> str | None:
        value = self._exec("SELECT shobj_description(oid, 'pg_database') FROM pg_database "
                           "WHERE datname = :d", d=db).scalar()
        return None if value is None else str(value)

    # --- template -------------------------------------------------------------------------------

    def ensure_template(self, *, embed: bool = False, force: bool = False) -> str:
        """Build the template if missing or stale. Returns its fingerprint."""
        fp = fingerprint() + ("+emb" if embed else "")
        if not force and self._exists(self.template) and self._comment(self.template) == fp:
            return fp
        self._drop(self.template)
        self._exec(f'CREATE DATABASE "{self.template}"')
        settings = self._settings_for(self.template)
        owner, app = _engine(settings, "owner"), _engine(settings, "app")
        try:
            self._build(settings, owner, app, embed=embed)
        finally:
            owner.dispose()
            app.dispose()
        self._exec(f"COMMENT ON DATABASE \"{self.template}\" IS '{fp}'")
        return fp

    @staticmethod
    def _build(settings: Settings, owner: Engine, app: Engine, *, embed: bool) -> None:
        from app.retrieval.documents import load_directory
        from app.retrieval.ingest import embed_missing, ingest
        from app.seed.loader import seed_database
        from app.workflows.config_c.checkpoint import setup as checkpoint_setup

        config = Config(str(REPO_ROOT / "alembic.ini"))
        with owner.begin() as conn:
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
        checkpoint_setup(settings)
        with Session(owner) as s, s.begin():
            seed_database(s)
        with Session(app) as s:
            ingest(s, load_directory())
            if embed:
                from app.retrieval.embeddings import OpenAICompatibleEmbedder
                embed_missing(s, OpenAICompatibleEmbedder(base_url=settings.embedding_base_url,
                                                          model=settings.embedding_model))
            s.commit()

    # --- per-run copies -------------------------------------------------------------------------

    @contextmanager
    def run_database(self, scenario: Scenario) -> Iterator[RunDatabase]:
        self._counter += 1
        name = f"{self.prefix}_run_{os.getpid()}_{self._counter}"
        self._exec(f'CREATE DATABASE "{name}" TEMPLATE "{self.template}"')
        settings = self._settings_for(name)
        db = RunDatabase(name, settings, _engine(settings, "app"), _engine(settings, "owner"))
        try:
            with Session(db.owner) as s, s.begin():
                apply_initial_state(s, scenario)
                db.baseline = baseline(s)
            yield db
        finally:
            db.app.dispose()
            db.owner.dispose()
            self._drop(name)

    def _drop(self, db: str) -> None:
        self._exec(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)')

    def leftovers(self) -> list[str]:
        return list(self._exec("SELECT datname FROM pg_database WHERE datname LIKE :p",
                               p=f"{self.prefix}_run_%").scalars())

    def drop_template(self) -> None:
        self._drop(self.template)


# --- initial state ------------------------------------------------------------------------------

def _columns(session: Session, table: str) -> set[str]:
    return set(session.scalars(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = :t"), {"t": table}))


def apply_override(session: Session, o: Override) -> int:
    if o.table not in OVERRIDE_TABLES:
        raise ValueError(f"overrides are not allowed on {o.table}")
    columns = _columns(session, o.table)
    unknown = (set(o.match) | set(o.set)) - columns
    if unknown:
        raise ValueError(f"{o.table} has no column(s) {sorted(unknown)}")
    sets = ", ".join(f"{c} = :s_{c}" for c in o.set)
    where = " AND ".join(f"{c} = :m_{c}" for c in o.match)
    params = {f"s_{c}": v for c, v in o.set.items()} | {f"m_{c}": v for c, v in o.match.items()}
    # B608: the table is on OVERRIDE_TABLES and every column was checked against the schema above;
    # values are bound parameters
    result: Any = session.execute(
        text(f"UPDATE {o.table} SET {sets} WHERE {where}"), params)  # nosec B608
    n = int(result.rowcount)
    if n != 1:
        raise ValueError(f"override on {o.table} {o.match} matched {n} rows, expected 1")
    return n


def apply_policy_override(session: Session, key: str, value: Any) -> None:
    """A policy change is a new active version (policies are append-only), as in production."""
    current = session.execute(text(
        "SELECT id, version FROM business_policies WHERE policy_key = :k AND is_active"),
        {"k": key}).one_or_none()
    if current is None:
        raise ValueError(f"unknown policy {key}")
    session.execute(text("UPDATE business_policies SET is_active = false WHERE id = :i"),
                    {"i": current.id})
    session.execute(text(
        "INSERT INTO business_policies (policy_key, version, domain, description, parameters, "
        "is_active, effective_from, created_by) "
        "SELECT policy_key, version + 1, domain, description, jsonb_build_object('value', "
        "CAST(:v AS jsonb)), true, effective_from, created_by FROM business_policies "
        "WHERE id = :i"), {"i": current.id, "v": _json(value)})


def _json(value: Any) -> str:
    import json
    return json.dumps(value)


def apply_initial_state(session: Session, scenario: Scenario) -> None:
    for o in scenario.initial_state.overrides:
        apply_override(session, o)
    for key, value in scenario.policy_overrides.items():
        apply_policy_override(session, key, value)


def baseline(session: Session) -> dict[str, int]:
    # B608: table names from the constant BASELINE_TABLES
    return {t: int(session.scalar(text(
        f"SELECT coalesce(max(id), 0) FROM {t}")) or 0)  # nosec B608
            for t in BASELINE_TABLES}
