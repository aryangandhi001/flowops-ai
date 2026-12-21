"""Readable labels for audit rows: the business number or name of the record each row touched,
and the name of the person who acted. Read-only lookups, one query per record type on a page,
so the audit view never shows ``Lead 5`` or a bare UUID where people expect ``Meridian Hotels``
or ``INV-1006``. Anything unknown (a deleted id, a new record type) simply gets no label."""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ApprovalRequest,
    AuditLog,
    Company,
    Contact,
    CreditNote,
    Customer,
    Enquiry,
    Invoice,
    Lead,
    Opportunity,
    Order,
    Payment,
    Product,
    Quote,
    RefundRequest,
    SupportTicket,
    User,
)

# record type -> (model, the column people know it by)
_NUMBERED: dict[str, tuple[Any, Any]] = {
    "support_ticket": (SupportTicket, SupportTicket.ticket_number),
    "enquiry": (Enquiry, Enquiry.reference),
    "quote": (Quote, Quote.quote_number),
    "order": (Order, Order.order_number),
    "invoice": (Invoice, Invoice.invoice_number),
    "refund_request": (RefundRequest, RefundRequest.refund_number),
    "credit_note": (CreditNote, CreditNote.credit_note_number),
    "payment": (Payment, Payment.payment_reference),
    "customer": (Customer, Customer.customer_number),
    "product": (Product, Product.sku),
    "user": (User, User.display_name),
}
_BY_COMPANY: dict[str, Any] = {"lead": Lead, "opportunity": Opportunity}


def _int_ids(ids: Iterable[str]) -> list[int]:
    return [int(i) for i in ids if i.isdigit()]


def record_labels(session: Session, keys: Iterable[tuple[str, str | None]]) -> dict[
        tuple[str, str], str]:
    """``{(entity_type, entity_id): label}`` for the keys that resolve."""
    wanted: dict[str, set[str]] = defaultdict(set)
    for entity_type, entity_id in keys:
        if entity_id:
            wanted[entity_type].add(entity_id)
    out: dict[tuple[str, str], str] = {}
    for entity_type, ids in wanted.items():
        if entity_type in _NUMBERED:
            model, column = _NUMBERED[entity_type]
            for pk, label in session.execute(
                    select(model.id, column).where(model.id.in_(_int_ids(ids)))).all():
                out[(entity_type, str(pk))] = str(label)
        elif entity_type in _BY_COMPANY:
            model = _BY_COMPANY[entity_type]
            for pk, name in session.execute(
                    select(model.id, Company.name).join(Company, model.company_id == Company.id)
                    .where(model.id.in_(_int_ids(ids)))).all():
                out[(entity_type, str(pk))] = name
        elif entity_type == "company":
            for pk, name in session.execute(select(Company.id, Company.name)
                                            .where(Company.id.in_(_int_ids(ids)))).all():
                out[(entity_type, str(pk))] = name
        elif entity_type == "contact":
            for pk, name, company in session.execute(
                    select(Contact.id, Contact.full_name, Company.name)
                    .join(Company, Contact.company_id == Company.id)
                    .where(Contact.id.in_(_int_ids(ids)))).all():
                out[(entity_type, str(pk))] = f"{name} · {company}"
        elif entity_type == "import":                    # entity_id is "products:5"
            for i in ids:
                kind, _, count = i.partition(":")
                if count.isdigit():
                    out[(entity_type, i)] = f"{count} {kind} rows" if kind == "companies" \
                        else f"{count} {kind}"
        elif entity_type == "approval_request":         # label it by what it approves
            uuids = []
            for i in ids:
                try:
                    uuids.append(uuid.UUID(i))
                except ValueError:
                    continue
            targets = session.execute(select(ApprovalRequest.id, ApprovalRequest.entity_type,
                                             ApprovalRequest.entity_id)
                                      .where(ApprovalRequest.id.in_(uuids))).all()
            inner = record_labels(session, [(t, str(e)) for _, t, e in targets
                                            if t != "approval_request"])
            for pk, target_type, target_id in targets:
                label = inner.get((target_type, str(target_id)))
                if label:
                    out[(entity_type, str(pk))] = label
    return out


def user_names(session: Session, user_ids: Iterable[int | None]) -> dict[int, str]:
    ids = {i for i in user_ids if i is not None}
    if not ids:
        return {}
    return dict(session.execute(select(User.id, User.display_name)
                                .where(User.id.in_(ids))).tuples().all())


def audit_rows(session: Session, rows: list[AuditLog]) -> list[dict[str, Any]]:
    """Audit rows as dicts with ``actor_name`` and ``record_label`` added."""
    labels = record_labels(session, [(r.entity_type, r.entity_id) for r in rows])
    names = user_names(session, [r.actor_user_id for r in rows])
    return [{**{c.key: getattr(r, c.key) for c in AuditLog.__table__.columns},
             "actor_name": names.get(r.actor_user_id) if r.actor_user_id else None,
             "record_label": labels.get((r.entity_type, r.entity_id or ""))}
            for r in rows]
