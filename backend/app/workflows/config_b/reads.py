"""Read tools for Config B (docs/architecture/01-architecture.md §7.1: "In Config B the LLM may call
them freely").

Config C reads records in deterministic code (``resolve_context``); Config B's model has to look
things up itself before it can fill a write tool's arguments, so it gets these lookups. They are
plain functions behind an RBAC check, not executor tools: they change nothing, and FlowOps-Bench
counts only write tools (``06`` §4). Each returns small JSON-able facts, never ORM objects.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import Permission
from app.models import Company, Customer, Invoice, Order, Payment, SupportTicket
from app.workflows.config_a.playbooks import find_customers_named, order_lines

_STRICT = ConfigDict(extra="forbid", frozen=True)
Short = Annotated[str, Field(min_length=1, max_length=120)]


class FindCustomer(BaseModel):
    model_config = _STRICT
    query: Short                      # a company name or a CUST- number


class FindOrders(BaseModel):
    model_config = _STRICT
    customer_number: Short


class GetOrder(BaseModel):
    model_config = _STRICT
    order_number: Short


class GetInvoice(BaseModel):
    model_config = _STRICT
    invoice_number: Short


class GetTicket(BaseModel):
    model_config = _STRICT
    ticket_number: Short


class FindPayment(BaseModel):
    model_config = _STRICT
    payment_reference: Short


def _invoice_facts(inv: Invoice) -> dict[str, Any]:
    return {"invoice_number": inv.invoice_number, "status": inv.status,
            "total_amount": str(inv.total_amount), "amount_paid": str(inv.amount_paid),
            "amount_refunded": str(inv.amount_refunded),
            "amount_credited": str(inv.amount_credited)}


def find_customer(s: Session, a: FindCustomer) -> dict[str, Any]:
    if a.query.upper().startswith("CUST-"):
        found = list(s.scalars(select(Customer).where(Customer.customer_number
                                                      == a.query.upper())))
    else:
        found = find_customers_named(s, a.query)
    rows = []
    for c in found:
        company = s.get(Company, c.company_id)
        rows.append({"customer_number": c.customer_number,
                     "company": company.name if company else None})
    return {"customers": rows}


def find_orders(s: Session, a: FindOrders) -> dict[str, Any]:
    customer = s.scalar(select(Customer).where(Customer.customer_number == a.customer_number))
    if customer is None:
        return {"error": f"no customer {a.customer_number}"}
    orders = s.scalars(select(Order).where(Order.customer_id == customer.id)
                       .order_by(Order.ordered_at.desc()))
    return {"orders": [{"order_number": o.order_number, "status": o.status,
                        "order_type": o.order_type,
                        "ordered_at": o.ordered_at.date().isoformat(),
                        "delivered_at": o.delivered_at.date().isoformat()
                        if o.delivered_at else None,
                        "skus": [p.sku for _, p in order_lines(s, o)]} for o in orders]}


def get_order(s: Session, a: GetOrder) -> dict[str, Any]:
    order = s.scalar(select(Order).where(Order.order_number == a.order_number))
    if order is None:
        return {"error": f"no order {a.order_number}"}
    invoice = s.scalar(select(Invoice).where(Invoice.order_id == order.id))
    customer = s.get(Customer, order.customer_id)
    return {"order_number": order.order_number, "status": order.status,
            "customer_number": customer.customer_number if customer else None,
            "ordered_at": order.ordered_at.date().isoformat(),
            "delivered_at": order.delivered_at.date().isoformat() if order.delivered_at else None,
            "lines": [{"sku": p.sku, "name": p.name, "quantity": line.quantity,
                       "unit_price": str(line.unit_price), "physical": p.is_physical}
                      for line, p in order_lines(s, order)],
            "subtotal": str(order.subtotal), "tax_amount": str(order.tax_amount),
            "total_amount": str(order.total_amount),
            "invoice": _invoice_facts(invoice) if invoice else None}


def get_invoice(s: Session, a: GetInvoice) -> dict[str, Any]:
    inv = s.scalar(select(Invoice).where(Invoice.invoice_number == a.invoice_number))
    return _invoice_facts(inv) if inv else {"error": f"no invoice {a.invoice_number}"}


def get_ticket(s: Session, a: GetTicket) -> dict[str, Any]:
    t = s.scalar(select(SupportTicket).where(SupportTicket.ticket_number == a.ticket_number))
    if t is None:
        return {"error": f"no ticket {a.ticket_number}"}
    order = s.get(Order, t.order_id) if t.order_id else None
    return {"ticket_number": t.ticket_number, "status": t.status, "category": t.category,
            "order_number": order.order_number if order else None}


def find_payment(s: Session, a: FindPayment) -> dict[str, Any]:
    p = s.scalar(select(Payment).where(Payment.payment_reference == a.payment_reference))
    if p is None:
        return {"error": f"no payment {a.payment_reference}"}
    customer = s.get(Customer, p.customer_id) if p.customer_id else None
    return {"payment_reference": p.payment_reference, "amount": str(p.amount),
            "status": p.status, "memo": p.memo,
            "customer_number": customer.customer_number if customer else None}


@dataclass(frozen=True)
class ReadTool:
    name: str
    description: str
    args: type[BaseModel]
    permission: Permission
    fn: Callable[[Session, Any], dict[str, Any]]


READ_TOOLS: dict[str, ReadTool] = {t.name: t for t in (
    ReadTool("find_customer", "Find customers by company name or CUST- number.", FindCustomer,
             Permission.SALES_READ, find_customer),
    ReadTool("find_orders", "List a customer's orders with status, dates and SKUs.", FindOrders,
             Permission.ORDERS_READ, find_orders),
    ReadTool("get_order", "One order: lines, prices, totals, delivery date and its invoice.",
             GetOrder, Permission.ORDERS_READ, get_order),
    ReadTool("get_invoice", "One invoice: total, paid, refunded, credited, status.", GetInvoice,
             Permission.FINANCE_READ, get_invoice),
    ReadTool("get_ticket", "One support ticket: status, category, order.", GetTicket,
             Permission.SUPPORT_READ, get_ticket),
    ReadTool("find_payment", "One received payment: amount, memo, status, payer.", FindPayment,
             Permission.FINANCE_READ, find_payment),
)}
