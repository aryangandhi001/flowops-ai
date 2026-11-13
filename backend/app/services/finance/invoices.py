"""Invoice generation: exactly one invoice per non-zero order (``invoices.order_id`` is unique)."""

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, PolicyDeniedError
from app.models import Customer, Invoice, Order
from app.models.enums import InvoiceStatus, OrderStatus


def order_by_number(session: Session, number: str, *, lock: bool = False) -> Order:
    query = select(Order).where(Order.order_number == number)
    order = session.scalar(
        query.with_for_update().execution_options(populate_existing=True)
        if lock else query)
    if order is None:
        raise NotFoundError(f"order {number} not found")
    return order


def existing_invoice(session: Session, order: Order) -> Invoice | None:
    return session.scalar(select(Invoice).where(Invoice.order_id == order.id))


def generate(session: Session, *, order: Order, issue_date: dt.date) -> tuple[Invoice, bool]:
    """Return ``(invoice, created)``. A second call for the same order returns the first invoice:
    a redelivered ``order.created`` event is harmless."""
    found = existing_invoice(session, order)
    if found is not None:
        return found, False
    if order.status == OrderStatus.CANCELLED:
        raise PolicyDeniedError(f"order {order.order_number} is cancelled")
    if order.total_amount <= 0:
        raise PolicyDeniedError(f"order {order.order_number} has no value to invoice")
    customer = session.get(Customer, order.customer_id)
    assert customer is not None
    invoice = Invoice(order_id=order.id, customer_id=order.customer_id,
                      status=InvoiceStatus.ISSUED, issue_date=issue_date,
                      due_date=issue_date + dt.timedelta(days=customer.payment_terms_days),
                      subtotal=order.subtotal, tax_amount=order.tax_amount,
                      total_amount=order.total_amount)
    session.add(invoice)
    session.flush()
    session.refresh(invoice, ["invoice_number"])
    return invoice, True
