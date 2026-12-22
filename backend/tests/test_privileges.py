"""Database privileges: what the application role may not do, and what nobody may do.

"Financial records are never deleted" and "the audit log is append-only" are enforced by
PostgreSQL, not by application discipline. These tests show the database refusing.
"""

import factories as f
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

APP_ROLE = "flowops_app_role"


def _relations(db: Session, kind: str) -> list[str]:
    return list(db.execute(text(
        "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
        "AND relkind = :k AND relname <> 'alembic_version' ORDER BY relname"),
        {"k": kind}).scalars())


def _has(db: Session, relation: str, privilege: str) -> bool:
    return bool(db.execute(text("SELECT has_table_privilege(:r, :t, :p)"),
                           {"r": APP_ROLE, "t": relation, "p": privilege}).scalar_one())


def test_app_role_has_no_delete_or_truncate_anywhere(db: Session) -> None:
    tables = _relations(db, "r")
    assert len(tables) == 38   # incl. 0004-0012 (limits, payouts, email, health, MFA, enquiries,
    #                            the demo marker)
    for privilege in ("DELETE", "TRUNCATE"):
        allowed = [t for t in tables if _has(db, t, privilege)]
        assert not allowed, f"app role has {privilege} on {allowed}"


def test_app_role_audit_log_is_insert_and_select_only(db: Session) -> None:
    assert _has(db, "audit_logs", "INSERT") and _has(db, "audit_logs", "SELECT")
    assert not _has(db, "audit_logs", "UPDATE")


def test_invoice_balances_view_is_read_only_for_app(db: Session) -> None:
    assert _relations(db, "v") == ["invoice_balances"]
    assert _has(db, "invoice_balances", "SELECT")
    assert not _has(db, "invoice_balances", "INSERT")
    assert not _has(db, "invoice_balances", "UPDATE")


def test_app_role_delete_is_refused_by_postgres(db: Session) -> None:
    with pytest.raises(ProgrammingError) as caught, db.begin_nested():
        db.execute(text("DELETE FROM invoices WHERE invoice_number = 'INV-1001'"))
    assert caught.value.orig.sqlstate == "42501"  # type: ignore[union-attr]  insufficient_privilege


def test_app_role_cannot_update_audit_rows(db: Session) -> None:
    f.make_audit(db)
    with pytest.raises(ProgrammingError) as caught, db.begin_nested():
        db.execute(text("UPDATE audit_logs SET action = 'tampered'"))
    assert caught.value.orig.sqlstate == "42501"  # type: ignore[union-attr]


@pytest.mark.parametrize("statement", [
    "UPDATE audit_logs SET action = 'tampered'",
    "DELETE FROM audit_logs",
    "TRUNCATE audit_logs",
])
def test_trigger_blocks_even_the_owner(owner_db: Session, statement: str) -> None:
    f.make_audit(owner_db)
    with pytest.raises(IntegrityError, match="append-only") as caught, owner_db.begin_nested():
        owner_db.execute(text(statement))
    assert caught.value.orig.sqlstate == "23000"  # type: ignore[union-attr]


def test_app_role_cannot_advance_sequences_arbitrarily(db: Session) -> None:
    """setval needs UPDATE on the sequence; the app gets only USAGE (nextval) and SELECT."""
    with pytest.raises(ProgrammingError) as caught, db.begin_nested():
        db.execute(text("SELECT setval('invoice_number_seq', 1)"))
    assert caught.value.orig.sqlstate == "42501"  # type: ignore[union-attr]
