"""One throw-away account per visitor of the public demo.

A shared guest account would let every visitor read the others' runs, because a run is visible to
whoever started it. So each visit gets its own account with the ``guest`` role: no password, no
email (the address uses the reserved ``.invalid`` domain) and nothing about the visitor. The next
reset deletes it.
"""

import datetime as dt
import secrets

from sqlalchemy.orm import Session

from app.audit.chain import AuditEvent, append_audit
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import DependencyUnavailableError
from app.core.security import Role
from app.demo.schedule import next_boundary
from app.models import DemoInstall, User
from app.models.enums import ActorType, AuditOutcome


def enter(session: Session, *, clock: Clock) -> User:
    """Create the visitor's account. The caller commits."""
    if session.get(DemoInstall, "demo") is None:
        # Demo mode is on, but nobody prepared this database: never let strangers into it.
        raise DependencyUnavailableError("the demo is not ready yet; please try again later")
    code = secrets.token_hex(6)
    user = User(email=f"guest-{code}@demo.invalid", display_name=f"Guest {code[:4].upper()}",
                role=Role.GUEST, is_active=True, token_version=0, last_login_at=clock.now())
    session.add(user)
    session.flush()
    append_audit(session, AuditEvent(
        actor_type=ActorType.USER, actor_user_id=user.id, action="demo.enter",
        entity_type="user", entity_id=user.id, outcome=AuditOutcome.SUCCEEDED), clock=clock)
    return user


def session_ttl(settings: Settings, now: dt.datetime) -> dt.timedelta:
    """A guest's session ends when the sample data is restored (which deletes the account)."""
    return next_boundary(now, settings.demo_reset_hours) - now
