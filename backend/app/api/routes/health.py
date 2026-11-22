"""Liveness and readiness.

``/healthz`` answers "is the process up?" and touches nothing else, so an orchestrator restarts
the process only when the process itself is broken. ``/readyz`` answers "can it serve requests?":
the database must be reachable and migrated to the revision this code expects. Mixing the two
would make a database outage look like a dead process and trigger pointless restarts.
"""

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import __version__
from app.api.deps import SessionDep
from app.core.config import REPO_ROOT
from app.core.errors import DependencyUnavailableError

router = APIRouter(tags=["operations"])


def expected_revision() -> str | None:
    script = ScriptDirectory.from_config(Config(str(REPO_ROOT / "alembic.ini")))
    return script.get_current_head()


@router.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/readyz")
def readyz(session: SessionDep) -> dict[str, str | None]:
    try:
        current = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except SQLAlchemyError as exc:
        raise DependencyUnavailableError("database is unreachable or not migrated") from exc
    expected = expected_revision()
    if current != expected:
        raise DependencyUnavailableError(
            "database schema is not at the expected revision",
            extra={"current_revision": current, "expected_revision": expected})
    return {"status": "ready", "revision": current}
