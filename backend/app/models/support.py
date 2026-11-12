"""Support tickets. Specification: docs/architecture/02-data-model.md §3.3."""

import datetime as dt

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, IdPk, Timestamps, Versioned, business_number, enum_column
from app.models.enums import (
    ResolutionType,
    TicketCategory,
    TicketChannel,
    TicketPriority,
    TicketStatus,
)


class SupportTicket(IdPk, Timestamps, Versioned, Base):
    __tablename__ = "support_tickets"

    ticket_number: Mapped[str] = business_number("TCK", "ticket_number_seq")
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"), index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), index=True)
    channel: Mapped[TicketChannel] = enum_column(TicketChannel, "channel")
    subject: Mapped[str] = mapped_column(String(200))
    # Customer-authored, UNTRUSTED text. Never interpreted as instructions.
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[TicketCategory | None] = enum_column(TicketCategory, "category")
    priority: Mapped[TicketPriority] = enum_column(
        TicketPriority, "priority", default=TicketPriority.MEDIUM)
    status: Mapped[TicketStatus] = enum_column(TicketStatus, "status", default=TicketStatus.OPEN)
    resolution_type: Mapped[ResolutionType | None] = enum_column(ResolutionType, "resolution_type")
    resolution_summary: Mapped[str | None] = mapped_column(Text)
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[dt.datetime | None]

    __table_args__ = (
        CheckConstraint("char_length(description) <= 5000", name="description_length"),
        CheckConstraint(
            "status NOT IN ('resolved', 'closed') "
            "OR (resolution_type IS NOT NULL AND resolved_at IS NOT NULL)",
            name="resolved_has_resolution"),
        Index("ix_support_tickets_status_priority", "status", "priority"),
    )
