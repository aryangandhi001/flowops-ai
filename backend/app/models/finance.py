"""Finance entities. Specification: docs/architecture/02-data-model.md §3.4.

Money invariants live in CHECK constraints so that the *database* rejects impossible states
(over-refunding, over-allocation, status disagreeing with amounts) even if service code is wrong.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.money import CURRENCY
from app.database.base import (
    Base,
    CreatedAt,
    IdPk,
    Timestamps,
    Versioned,
    business_number,
    enum_column,
)
from app.models.enums import (
    CreditNoteStatus,
    GatewayPayoutStatus,
    InvoiceKind,
    InvoiceStatus,
    PaymentMethod,
    PaymentStatus,
    PayoutMethod,
    ReconciliationStatus,
    RefundStatus,
)

INR_ONLY = f"currency = '{CURRENCY}'"

# outstanding = total - credited - (paid - refunded); spelled out because CHECK constraints
# cannot reference other expressions or views.
_OUTSTANDING = "(total_amount - amount_credited - amount_paid + amount_refunded)"
_NET_PAID = "(amount_paid - amount_refunded)"


class Invoice(IdPk, Timestamps, Versioned, Base):
    __tablename__ = "invoices"

    invoice_number: Mapped[str] = business_number("INV", "invoice_number_seq")
    # One invoice per order: a retried or redelivered order.created event cannot double-bill.
    # NULL only for an opening balance (Phase 13, migration 0010): an invoice still open in the
    # accounting software when the business started using FlowOps; it has no FlowOps order.
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), unique=True)
    kind: Mapped[InvoiceKind] = enum_column(InvoiceKind, "kind", server_default="order")
    external_number: Mapped[str | None] = mapped_column(String(40))   # Tally / Zoho number
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    status: Mapped[InvoiceStatus] = enum_column(InvoiceStatus, "status",
                                                default=InvoiceStatus.ISSUED)
    issue_date: Mapped[dt.date] = mapped_column(Date)
    due_date: Mapped[dt.date] = mapped_column(Date)
    subtotal: Mapped[Decimal]
    tax_amount: Mapped[Decimal]
    total_amount: Mapped[Decimal]
    amount_paid: Mapped[Decimal] = mapped_column(server_default=text("0"))
    amount_refunded: Mapped[Decimal] = mapped_column(server_default=text("0"))
    amount_credited: Mapped[Decimal] = mapped_column(server_default=text("0"))
    currency: Mapped[str] = mapped_column(String(3), server_default=CURRENCY)
    reconciliation_status: Mapped[ReconciliationStatus] = enum_column(
        ReconciliationStatus, "reconciliation_status", default=ReconciliationStatus.UNRECONCILED)
    reconciled_at: Mapped[dt.datetime | None]

    __table_args__ = (
        CheckConstraint(INR_ONLY, name="currency_inr"),
        CheckConstraint("total_amount = subtotal + tax_amount", name="total_arithmetic"),
        CheckConstraint("total_amount > 0", name="total_positive"),
        CheckConstraint("amount_paid >= 0 AND amount_refunded >= 0 AND amount_credited >= 0",
                        name="amounts_nonnegative"),
        CheckConstraint("amount_refunded <= amount_paid", name="refunded_le_paid"),
        CheckConstraint(f"{_NET_PAID} + amount_credited <= total_amount",
                        name="settlement_le_total"),
        CheckConstraint("due_date >= issue_date", name="due_after_issue"),
        CheckConstraint("(kind = 'order') = (order_id IS NOT NULL)", name="kind_matches_order"),
        Index("uq_invoices_external_number", "external_number", unique=True,
              postgresql_where=text("external_number IS NOT NULL")),
        CheckConstraint(
            f"(status = 'void' AND amount_paid = 0) "
            f"OR (status = 'paid' AND {_OUTSTANDING} = 0) "
            f"OR (status = 'partially_paid' AND {_OUTSTANDING} > 0 AND {_NET_PAID} > 0) "
            f"OR (status = 'issued' AND {_OUTSTANDING} > 0 AND {_NET_PAID} = 0)",
            name="status_matches_amounts"),
        Index("ix_invoices_status", "status"),
    )


class Payment(IdPk, Timestamps, Versioned, Base):
    __tablename__ = "payments"

    # Bank/UPI transaction reference: importing the same record twice is impossible.
    payment_reference: Mapped[str] = mapped_column(String(64), unique=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    amount: Mapped[Decimal]
    currency: Mapped[str] = mapped_column(String(3), server_default=CURRENCY)
    received_at: Mapped[dt.datetime]
    payer_name: Mapped[str] = mapped_column(String(200))
    memo: Mapped[str | None] = mapped_column(String(500))   # UNTRUSTED text
    method: Mapped[PaymentMethod] = enum_column(PaymentMethod, "method")
    status: Mapped[PaymentStatus] = enum_column(PaymentStatus, "status",
                                                default=PaymentStatus.UNMATCHED)
    allocated_amount: Mapped[Decimal] = mapped_column(server_default=text("0"))

    __table_args__ = (
        CheckConstraint(INR_ONLY, name="currency_inr"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("allocated_amount >= 0 AND allocated_amount <= amount",
                        name="allocated_within_amount"),
        CheckConstraint(
            "(status <> 'unmatched' OR allocated_amount = 0) "
            "AND (status <> 'allocated' OR allocated_amount = amount) "
            "AND (status <> 'partially_allocated' OR (allocated_amount > 0 "
            "AND allocated_amount < amount))",
            name="status_matches_allocation"),
        Index("ix_payments_customer_received", "customer_id", "received_at"),
        Index("ix_payments_status", "status"),
    )


class PaymentAllocation(IdPk, CreatedAt, Base):
    """Immutable link: which part of which payment settles which invoice."""

    __tablename__ = "payment_allocations"

    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"))
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    amount: Mapped[Decimal]
    tool_execution_id: Mapped[int | None] = mapped_column(
        ForeignKey("tool_executions.id"), index=True)

    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        UniqueConstraint("payment_id", "invoice_id"),
    )


class CreditNote(IdPk, Timestamps, Base):
    """Created only when issued; a *proposed* credit note lives in approval_requests.payload."""

    __tablename__ = "credit_notes"

    credit_note_number: Mapped[str] = business_number("CN", "credit_note_number_seq")
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    refund_request_id: Mapped[int | None] = mapped_column(
        ForeignKey("refund_requests.id"), unique=True)   # one credit note per refund
    source_ticket_id: Mapped[int | None] = mapped_column(
        ForeignKey("support_tickets.id"), index=True)
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approval_requests.id"), index=True)
    amount: Mapped[Decimal]
    currency: Mapped[str] = mapped_column(String(3), server_default=CURRENCY)
    reason_code: Mapped[str] = mapped_column(String(40))
    reason_text: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[CreditNoteStatus] = enum_column(CreditNoteStatus, "status",
                                                   default=CreditNoteStatus.ISSUED)
    issued_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))

    __table_args__ = (
        CheckConstraint(INR_ONLY, name="currency_inr"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )


class RefundRequest(IdPk, Timestamps, Versioned, Base):
    """'Recommended' (requested / pending_approval) and 'issued' (processed) are distinct states."""

    __tablename__ = "refund_requests"

    refund_number: Mapped[str] = business_number("RF", "refund_number_seq")
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("support_tickets.id"))
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approval_requests.id"), index=True)
    amount: Mapped[Decimal]
    currency: Mapped[str] = mapped_column(String(3), server_default=CURRENCY)
    reason_code: Mapped[str] = mapped_column(String(40))
    status: Mapped[RefundStatus] = enum_column(RefundStatus, "status",
                                               default=RefundStatus.REQUESTED)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    gateway_reference: Mapped[str | None] = mapped_column(String(64))
    processed_at: Mapped[dt.datetime | None]
    failure_reason: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        CheckConstraint(INR_ONLY, name="currency_inr"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint(
            "status <> 'processed' OR (gateway_reference IS NOT NULL AND processed_at IS NOT NULL)",
            name="processed_has_gateway_ref"),
        # One live refund per ticket: retries cannot double-refund.
        Index("uq_refund_requests_live_per_ticket", "ticket_id", unique=True,
              postgresql_where=text(
                  "ticket_id IS NOT NULL AND status NOT IN ('rejected', 'failed')")),
    )


class SimGatewayPayout(IdPk, CreatedAt, Base):
    """Simulated external payout provider's ledger. Deliberately has no FK to our tables and is
    accessed only through GatewayClient on its own connection and transaction (ADR-0007)."""

    __tablename__ = "sim_gateway_payouts"

    idempotency_key: Mapped[str] = mapped_column(String(100), unique=True)
    refund_number: Mapped[str] = mapped_column(String(20))
    amount: Mapped[Decimal]
    status: Mapped[GatewayPayoutStatus] = enum_column(GatewayPayoutStatus, "status")
    gateway_reference: Mapped[str] = mapped_column(String(64), unique=True)

    __table_args__ = (CheckConstraint("amount > 0", name="amount_positive"),)


class RefundPayout(IdPk, CreatedAt, Base):
    """A refund paid by finance from the bank, outside FlowOps (manual payout mode, gap P2).

    Written once by ``record_refund_payout``. The application role may insert and read rows and
    update **only** ``reference`` (a column-level grant, migration 0005): amount, refund and date
    cannot change once recorded, and nothing can be deleted. A UTR is unique: one bank transfer
    cannot settle two refunds. A mistyped UTR is corrected by a finance manager with
    ``correct_refund_payout_reference``, which keeps the old value in the audit trail."""

    __tablename__ = "refund_payouts"

    refund_request_id: Mapped[int] = mapped_column(ForeignKey("refund_requests.id"), unique=True)
    reference: Mapped[str] = mapped_column(String(32), unique=True)
    method: Mapped[PayoutMethod] = enum_column(PayoutMethod, "method")
    amount: Mapped[Decimal]
    paid_on: Mapped[dt.date] = mapped_column(Date)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (CheckConstraint("amount > 0", name="amount_positive"),)

