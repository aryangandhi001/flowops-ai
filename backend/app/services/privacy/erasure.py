"""Erase one contact's personal data on request (India's DPDP Act 2023, the data principal's
right to erasure). Admins only (the API route checks ``user.manage``).

The work happens in ``flowops_erase_contact`` (migration 0009, ``SECURITY DEFINER``): it replaces
the contact's name, email and phone with a tombstone and every whole occurrence of them in free
text with "[erased]", across tickets, runs, tool executions, approvals' notes, escalations,
events, emails and model outputs. Business and accounting records and the audit trail are kept;
the audit row written here records who erased which contact and why, without the data.
"""

import datetime as dt

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.audit.chain import AuditEvent, append_audit
from app.core.clock import Clock
from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.models import Contact, User
from app.models.enums import ActorType, AuditOutcome


def _same_name(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def erase_contact(session: Session, *, actor: User, contact_id: int, reason: str,
                  confirm_name: str, clock: Clock) -> dict[str, int]:
    """Erase and audit; returns how many values were replaced per table and column. The caller
    commits."""
    contact = session.get(Contact, contact_id, with_for_update=True)
    if contact is None:
        raise NotFoundError("no such contact")
    if contact.erased_at is not None:
        raise ConflictError("this contact's personal data was already erased")
    if not _same_name(confirm_name, contact.full_name):
        raise ValidationFailedError("type the contact's full name exactly as shown, to confirm")
    if len(reason.strip()) < 5:
        raise ValidationFailedError("say why (for example the request's reference)")
    try:
        with session.begin_nested():
            counts = session.scalar(text("SELECT flowops_erase_contact(:id)"), {"id": contact_id})
    except DBAPIError as exc:          # raised by the function: gone or erased meanwhile
        raise ConflictError("the contact could not be erased; reload and try again") from exc
    session.expire(contact)
    scrubbed = {str(k): int(v) for k, v in (counts or {}).items()}
    append_audit(session, AuditEvent(
        actor_type=ActorType.USER, actor_user_id=actor.id, action="contact.erased",
        entity_type="contact", entity_id=contact_id, outcome=AuditOutcome.SUCCEEDED,
        changes={"reason": reason.strip()[:500], "scrubbed": scrubbed,
                 "erased_at": dt.datetime.now(dt.UTC)}), clock=clock)
    return scrubbed
