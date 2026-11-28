"""Append-only, hash-chained audit log (docs/architecture/01-architecture.md §11).

Each row stores ``row_hash = sha256(canonical(row fields + prev_hash))`` and the ``prev_hash`` of
the row before it. Changing, removing or reordering any row breaks every later link, and
:func:`verify_chain` reports the first broken one.

Concurrency: two transactions appending at once could both read the same predecessor and fork
the chain. :func:`append_audit` therefore takes a transaction-scoped advisory lock before reading
the predecessor; the lock is released at commit or rollback, so chain writes are serialized only
for the short end of each transaction.

This gives tamper *evidence*, not tamper *proofing*: a superuser can disable the trigger and
recompute the whole chain. Anchoring chain heads outside the database is the stretch goal.
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.canonical import sha256_hex, to_jsonable
from app.core.clock import Clock
from app.models import AuditLog
from app.models.enums import ActorType, AuditOutcome
from app.observability.logging import REDACTED, redact

# Arbitrary constant identifying "the audit chain" among advisory locks.
AUDIT_CHAIN_LOCK = 0x4155_4449_5401  # "AUDIT" + 1

HASHED_FIELDS = (
    "occurred_at", "actor_type", "actor_user_id", "run_id", "tool_execution_id", "action",
    "entity_type", "entity_id", "changes", "policy_passed", "policy_refs", "approval_required",
    "approval_request_id", "outcome", "prev_hash",
)


@dataclass(frozen=True)
class AuditEvent:
    actor_type: ActorType
    action: str
    entity_type: str
    outcome: AuditOutcome
    actor_user_id: int | None = None
    run_id: uuid.UUID | None = None
    tool_execution_id: int | None = None
    entity_id: str | int | uuid.UUID | None = None
    changes: dict[str, Any] = field(default_factory=dict)
    policy_passed: bool | None = None
    policy_refs: list[Any] | None = None
    approval_required: bool | None = None
    approval_request_id: uuid.UUID | None = None


# Contact names in new audit rows (Phase 13, gap P10): the chain cannot be edited later, so a
# person's name is masked when the row is written (emails and phones already are, by redact()).
# Records keep their ids, so the audit page still shows who and what from the live tables.
_PERSON_KEYS = frozenset({"full_name", "contact_name"})


def _mask_people(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: (REDACTED if k in _PERSON_KEYS and v is not None else _mask_people(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_people(v) for v in value]
    return value


def compute_row_hash(row: AuditLog) -> str:
    return sha256_hex({name: getattr(row, name) for name in HASHED_FIELDS})


def append_audit(session: Session, event: AuditEvent, *, clock: Clock) -> AuditLog:
    """Insert one audit row in the caller's transaction, linked to the current chain head."""
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": AUDIT_CHAIN_LOCK})
    prev_hash = session.scalar(select(AuditLog.row_hash).order_by(AuditLog.id.desc()).limit(1))
    row = AuditLog(
        # microsecond precision is what TIMESTAMPTZ stores, so the hash survives a round trip
        occurred_at=clock.now().astimezone(dt.UTC),
        actor_type=event.actor_type,
        actor_user_id=event.actor_user_id,
        run_id=event.run_id,
        tool_execution_id=event.tool_execution_id,
        action=event.action,
        entity_type=event.entity_type,
        entity_id=None if event.entity_id is None else str(event.entity_id),
        # Stored exactly as hashed: redacted, then JSON-native (Decimal -> str), so re-reading
        # the JSONB and re-hashing gives the same digest.
        changes=to_jsonable(redact(_mask_people(event.changes))),
        policy_passed=event.policy_passed,
        policy_refs=None if event.policy_refs is None else to_jsonable(event.policy_refs),
        approval_required=event.approval_required,
        approval_request_id=event.approval_request_id,
        outcome=event.outcome,
        prev_hash=prev_hash,
    )
    row.row_hash = compute_row_hash(row)
    session.add(row)
    session.flush()
    return row


@dataclass(frozen=True)
class ChainReport:
    rows_checked: int
    first_broken_id: int | None
    reason: str | None

    @property
    def ok(self) -> bool:
        return self.first_broken_id is None


def verify_chain(session: Session, *, batch_size: int = 1000) -> ChainReport:
    """Recompute every link in id order; report the first row whose link or hash is wrong."""
    expected_prev: str | None = None
    checked, last_id = 0, 0
    while True:
        rows = session.scalars(select(AuditLog).where(AuditLog.id > last_id)
                               .order_by(AuditLog.id).limit(batch_size)).all()
        if not rows:
            return ChainReport(checked, None, None)
        for row in rows:
            if row.prev_hash != expected_prev:
                return ChainReport(checked, row.id, "prev_hash does not match the previous row")
            if compute_row_hash(row) != row.row_hash:
                return ChainReport(checked, row.id, "row content does not match row_hash")
            expected_prev, last_id = row.row_hash, row.id
            checked += 1
