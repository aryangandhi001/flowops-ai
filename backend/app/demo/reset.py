"""Mark an empty database as a demo, and restore the sample data in a marked one.

The reset deletes business records, which the application role cannot do anywhere, so it runs as the
database owner. Two independent facts must both be true, and :func:`_require_demo` checks them
inside the transaction that deletes:

1. ``FLOWOPS_DEMO_MODE`` is on for this process;
2. this database holds the ``demo_install`` marker. :func:`sync` writes it only while the database
   has no business records at all, and removes it at the first start with demo mode off.

So pointing a demo server at a real database, or switching demo mode on in a real install, makes
the start-up step fail with an explanation. It can never lead to a reset.

Every table is listed in ``WIPED`` or ``KEPT``; a test fails when a new table is in neither.
"""

import datetime as dt
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from app.audit.chain import AuditEvent, append_audit
from app.core.clock import BUSINESS_TIMEZONE, Clock
from app.core.config import Settings
from app.core.errors import FlowOpsError
from app.database.session import session_scope
from app.demo.schedule import last_boundary
from app.models import DemoInstall, DomainEvent, Enquiry
from app.models.enums import ActorType, AuditOutcome, EnquiryStatus
from app.observability.logging import get_logger
from app.seed.loader import seed_database

log = get_logger("demo")
RESET_LOCK = 0x4445_4D4F_01               # "DEMO" + 1, among advisory locks
REDRAFT_DAYS = 14                         # website enquiries this recent get a new draft quote

WIPED = (
    "approval_requests", "audit_logs", "companies", "contacts", "credit_notes", "customers",
    "domain_events", "escalations", "invoices", "leads", "llm_calls", "opportunities",
    "order_lines", "orders", "payment_allocations", "payments", "quote_lines", "quotes",
    "refund_payouts", "refund_requests", "sim_gateway_payouts", "support_tickets",
    "tool_executions", "workflow_runs", "workflow_steps",
)
KEPT = {
    "users": "staff and sample accounts stay; guest accounts are deleted",
    "enquiries": "real people wrote these through the website form; only their links are cleared",
    "notifications": "the enquiry digest, alerts and password emails; the rest is deleted",
    "products": "the catalog: enquiries refer to it, and guests cannot change it",
    "business_policies": "configuration", "policy_documents": "configuration",
    "policy_chunks": "configuration", "mfa_recovery_codes": "staff sign-in",
    # B105: a table name and why it is kept, not a password.
    "password_reset_tokens": "staff sign-in",  # nosec B105
    "rate_limit_buckets": "limits outlive a reset",
    "system_heartbeats": "monitoring", "system_alerts": "monitoring",
    "demo_install": "the marker itself",
}
KEPT_EMAILS = ("enquiry", "alert", "password_reset")
CHECKPOINTS = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")    # schema langgraph


class DemoRefusedError(FlowOpsError):
    """The database may not be marked or reset. Nothing was changed."""

    code = "DEMO_REFUSED"
    http_status = 409
    title = "Not a demo database"


@dataclass(frozen=True)
class ResetReport:
    deleted: dict[str, int]
    seeded: dict[str, int]
    redrafted: int            # enquiries queued for a new draft quote


def _today(now: dt.datetime) -> dt.date:
    return now.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()


def _marker(session: Session, *, lock: bool = False) -> DemoInstall | None:
    query = select(DemoInstall).where(DemoInstall.name == "demo")
    return session.scalar(query.with_for_update() if lock else query)


def business_tables_in_use(session: Session) -> list[str]:
    """Tables a reset would touch that already hold rows. (Every table has fixed, known names.)"""
    ours = (*(t for t in WIPED if t != "audit_logs"), "enquiries")
    # B608: every name comes from the constant WIPED above; an identifier cannot be a parameter.
    return [t for t in ours
            if session.scalar(text(f"SELECT EXISTS (SELECT 1 FROM {t})"))]  # nosec B608


def sync(engine: Engine, *, settings: Settings, clock: Clock) -> str:
    """The start-up step: bring the marker in line with the setting. Returns what happened."""
    with session_scope(engine) as session:
        session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": RESET_LOCK})
        marker = _marker(session, lock=True)
        if not settings.demo_mode:
            if marker is None:
                return "demo mode is off"
            session.delete(marker)
            return ("demo mode is off: the demo marker was removed, so this database can never be "
                    "reset again")
        if marker is not None:
            return "demo mode is on; this database is a demo and is reset on schedule"
        if in_use := business_tables_in_use(session):
            raise DemoRefusedError(
                "FLOWOPS_DEMO_MODE is on, but this database already holds records in: "
                f"{', '.join(in_use)}. A demo deletes its records on a schedule, so it only runs "
                "in a database of its own. Use an empty database (another FLOWOPS_DB_NAME), or "
                "turn FLOWOPS_DEMO_MODE off. Nothing was changed.")
        now = clock.now()
        session.add(DemoInstall(name="demo", marked_at=now, last_reset_at=now, resets=0))
        session.flush()
        seeded = seed_database(session, today=_today(now))
        return f"demo mode is on: marked this empty database as a demo and loaded {seeded}"


def _require_demo(session: Session, settings: Settings) -> DemoInstall:
    if not settings.demo_mode:
        raise DemoRefusedError("FLOWOPS_DEMO_MODE is off; refusing to reset. Nothing was changed.")
    marker = _marker(session, lock=True)
    if marker is None:
        raise DemoRefusedError("this database was never marked as a demo; refusing to reset it. "
                               "Nothing was changed.")
    return marker


def is_due(session: Session, *, settings: Settings, now: dt.datetime) -> bool:
    """Cheap check for the worker (the application role can read the marker). An unmarked database
    is never due."""
    if not settings.demo_mode:
        return False
    marker = _marker(session)
    return marker is not None and marker.last_reset_at < last_boundary(
        now, settings.demo_reset_hours)


def reset(engine: Engine, *, settings: Settings, clock: Clock, only_if_due: bool = False
          ) -> ResetReport | None:
    """Delete everything visitors did and load the sample data again, in one transaction: other
    sessions see the old data until it commits, and any error leaves everything as it was.

    ``engine`` must be the owner's. Returns None when ``only_if_due`` and another worker was first.
    """
    with session_scope(engine) as session:
        session.execute(text("SET LOCAL lock_timeout = '10s'"))
        session.execute(text("SET LOCAL statement_timeout = '60s'"))
        session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": RESET_LOCK})
        marker = _require_demo(session, settings)
        now = clock.now()
        if only_if_due and marker.last_reset_at >= last_boundary(now, settings.demo_reset_hours):
            return None
        # Writers finish first, new ones wait: with foreign keys off below, a row written half way
        # through would survive pointing at a deleted one.
        session.execute(text(f"LOCK TABLE {', '.join((*WIPED, 'users', 'enquiries'))} "
                             "IN EXCLUSIVE MODE"))
        redraft = _release_enquiries(session, now)
        deleted = _delete(session)
        seeded = seed_database(session, today=_today(now))
        session.add_all(DomainEvent(
            event_type="enquiry.received", aggregate_type="enquiry", aggregate_id=enquiry_id,
            payload={"reference": reference}, available_at=now)
            for enquiry_id, reference in redraft)
        marker.last_reset_at, marker.resets = now, marker.resets + 1
        append_audit(session, AuditEvent(
            actor_type=ActorType.SYSTEM, action="demo.reset", entity_type="demo_install",
            entity_id="demo", outcome=AuditOutcome.SUCCEEDED,
            changes={"deleted": deleted, "seeded": seeded, "redrafted": len(redraft)}), clock=clock)
        report = ResetReport(deleted, seeded, len(redraft))
    log.info("demo_reset", deleted=sum(deleted.values()), redrafted=report.redrafted)
    return report


def _release_enquiries(session: Session, now: dt.datetime) -> list[tuple[int, str]]:
    """Unlink every enquiry from the records about to go. Recent ones that had a draft quote are
    prepared again by the worker, so a real enquiry still has its quote after a reset."""
    recent = session.execute(select(Enquiry.id, Enquiry.reference).where(
        Enquiry.status == EnquiryStatus.QUOTE_DRAFTED, Enquiry.cleared_at.is_(None),
        Enquiry.received_at >= now - dt.timedelta(days=REDRAFT_DAYS))
        .order_by(Enquiry.id.desc()).limit(50)).all()
    waiting = session.execute(select(Enquiry.id, Enquiry.reference).where(
        Enquiry.status == EnquiryStatus.RECEIVED)).all()       # its event is deleted below
    session.execute(text("UPDATE enquiries SET company_id = NULL, lead_id = NULL, quote_id = NULL"))
    session.execute(text("UPDATE enquiries SET status = 'received' WHERE id = ANY(:ids)"),
                    {"ids": [r.id for r in recent]})
    return [(r.id, r.reference) for r in (*waiting, *reversed(recent))]


def _delete(session: Session) -> dict[str, int]:
    def run(sql: str, **params: Any) -> int:
        return int(getattr(session.execute(text(sql), params), "rowcount", 0))

    # Replica mode (superuser, this transaction only) skips the foreign keys, whose cycles allow no
    # delete order, and the trigger that makes audit_logs append-only.
    session.execute(text("SET LOCAL session_replication_role = replica"))
    # B608: table names come from the constants WIPED and CHECKPOINTS; nothing from a caller.
    deleted = {table: run(f"DELETE FROM {table}") for table in WIPED}  # nosec B608
    for table in CHECKPOINTS:
        if session.scalar(select(func.to_regclass(f"langgraph.{table}"))) is not None:
            run(f"DELETE FROM langgraph.{table}")  # nosec B608
    session.execute(text("SET LOCAL session_replication_role = origin"))
    deleted["notifications"] = run("DELETE FROM notifications WHERE kind <> ALL(:kept)",
                                   kept=list(KEPT_EMAILS))
    # Foreign keys are on again: this fails, and undoes everything, if a kept row still needs one.
    # The id sequence never goes back, so an old guest token cannot match a new guest.
    deleted["users"] = run("DELETE FROM users WHERE role = 'guest'")
    return {table: count for table, count in deleted.items() if count}
