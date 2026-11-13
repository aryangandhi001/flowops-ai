"""Hash-chained audit log: appends link correctly, verification detects edits and deletions."""

import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.audit.chain import AuditEvent, append_audit, compute_row_hash, verify_chain
from app.core.canonical import canonical_json, sha256_hex
from app.core.clock import FrozenClock
from app.models import AuditLog
from app.models.enums import ActorType, AuditOutcome

CLOCK = FrozenClock(dt.datetime(2026, 10, 20, 10, 0, 0, 123456, tzinfo=dt.UTC))


def _event(action: str, **changes: object) -> AuditEvent:
    return AuditEvent(actor_type=ActorType.SYSTEM, action=action, entity_type="invoice",
                      entity_id=1001, outcome=AuditOutcome.SUCCEEDED, changes=dict(changes))


def _head(session: Session) -> str | None:
    return session.scalar(select(AuditLog.row_hash).order_by(AuditLog.id.desc()).limit(1))


def test_appends_form_a_chain_that_verifies(db: Session) -> None:
    before = _head(db)
    rows = [append_audit(db, _event(f"step.{i}"), clock=CLOCK) for i in range(3)]
    assert rows[0].prev_hash == before
    assert rows[1].prev_hash == rows[0].row_hash and rows[2].prev_hash == rows[1].row_hash
    db.expire_all()                                   # re-read from PostgreSQL, then re-hash
    report = verify_chain(db)
    assert report.ok and report.rows_checked >= 3


def test_hash_survives_the_database_round_trip(db: Session) -> None:
    row = append_audit(db, _event("invoice.paid", amount=Decimal("14160.00"), nested={"a": [1]}),
                       clock=CLOCK)
    stored_hash = row.row_hash
    db.expire_all()
    reread = db.get(AuditLog, row.id)
    assert reread is not None and compute_row_hash(reread) == stored_hash
    assert reread.changes == {"amount": "14160.00", "nested": {"a": [1]}}


def test_changes_are_redacted_before_hashing_and_storage(db: Session) -> None:
    row = append_audit(db, _event("contact.created", email="priya.sharma@abctech.example",
                                  note="call priya.sharma@abctech.example"), clock=CLOCK)
    assert row.changes == {"email": "[REDACTED]", "note": "call [REDACTED]"}


def test_verification_detects_an_edited_row(owner_db: Session) -> None:
    rows = [append_audit(owner_db, _event(f"edit.{i}"), clock=CLOCK) for i in range(3)]
    # Only possible after disabling the append-only trigger (owner of the table; rolled back).
    owner_db.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_no_update_delete"))
    owner_db.execute(text("UPDATE audit_logs SET action = 'forged' WHERE id = :id"),
                     {"id": rows[1].id})
    owner_db.expire_all()
    report = verify_chain(owner_db)
    assert report.first_broken_id == rows[1].id
    assert report.reason == "row content does not match row_hash"


def test_verification_detects_a_deleted_row(owner_db: Session) -> None:
    rows = [append_audit(owner_db, _event(f"del.{i}"), clock=CLOCK) for i in range(3)]
    owner_db.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_no_update_delete"))
    owner_db.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": rows[1].id})
    owner_db.expire_all()
    report = verify_chain(owner_db)
    assert report.first_broken_id == rows[2].id
    assert report.reason == "prev_hash does not match the previous row"


def test_canonical_json_is_order_independent_and_refuses_floats() -> None:
    assert canonical_json({"b": 1, "a": Decimal("2.50")}) == '{"a":"2.50","b":1}'
    assert sha256_hex({"x": 1, "y": 2}) == sha256_hex({"y": 2, "x": 1})
    with pytest.raises(TypeError, match="floats"):
        canonical_json({"amount": 1.5})
    with pytest.raises(ValueError, match="naive"):
        canonical_json(dt.datetime(2026, 1, 1))  # noqa: DTZ001 (the point of the test)
