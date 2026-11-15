"""Named entity views for grading: business numbers in, business facts out (06 §3).

Scenario assertions never mention internal ids. Each view here is a plain SQL ``SELECT`` that
joins a table to the natural keys of the records it refers to (an invoice's ``order_number``, a
refund's ``invoice_number`` and ``ticket_number``) and returns one flat dict per row.

The SQL is written by hand, independently of the ORM models and services the benchmark grades.
A grader built on the code under test would share that code's mistakes.

``_id`` is the row's primary key, used only to tell rows created during the run from rows of the
initial state (``new: true`` in an assertion's ``where``); assertions cannot refer to it.
"""

from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

VIEWS: dict[str, tuple[str | None, str]] = {
    # name: (baseline table for `new`, SQL)
    "leads": ("leads", """
        SELECT l.id AS _id, co.name AS company_name, co.domain AS company_domain,
               p.sku AS product_sku, l.quantity, l.budget_amount, l.source, l.status,
               l.qualification_score, u.email AS created_by
        FROM leads l JOIN companies co ON co.id = l.company_id
        JOIN products p ON p.id = l.product_id JOIN users u ON u.id = l.created_by"""),
    "companies": ("companies", """
        SELECT c.id AS _id, c.name AS company_name, c.normalized_name, c.domain
        FROM companies c"""),
    "opportunities": ("opportunities", """
        SELECT o.id AS _id, co.name AS company_name, p.sku AS product_sku, o.stage,
               o.expected_value, u.email AS owner
        FROM opportunities o JOIN leads l ON l.id = o.lead_id
        JOIN companies co ON co.id = o.company_id JOIN products p ON p.id = l.product_id
        JOIN users u ON u.id = o.owner_id"""),
    "quotes": ("quotes", """
        SELECT q.id AS _id, q.quote_number, co.name AS company_name, q.revision, q.status,
               q.subtotal, q.discount_pct, q.discount_amount, q.tax_amount, q.total,
               q.valid_until
        FROM quotes q JOIN opportunities o ON o.id = q.opportunity_id
        JOIN companies co ON co.id = o.company_id"""),
    "orders": ("orders", """
        SELECT o.id AS _id, o.order_number, c.customer_number, o.order_type, o.status,
               o.total_amount, q.quote_number, parent.order_number AS parent_order_number,
               t.ticket_number AS source_ticket_number
        FROM orders o JOIN customers c ON c.id = o.customer_id
        LEFT JOIN quotes q ON q.id = o.quote_id
        LEFT JOIN orders parent ON parent.id = o.parent_order_id
        LEFT JOIN support_tickets t ON t.id = o.source_ticket_id"""),
    "customers": (None, """
        SELECT c.customer_number, co.name AS company_name, c.credit_hold, c.payment_terms_days
        FROM customers c JOIN companies co ON co.id = c.company_id"""),
    "support_tickets": ("support_tickets", """
        SELECT t.id AS _id, t.ticket_number, c.customer_number, o.order_number, t.channel,
               t.category, t.priority, t.status, t.resolution_type
        FROM support_tickets t LEFT JOIN customers c ON c.id = t.customer_id
        LEFT JOIN orders o ON o.id = t.order_id"""),
    "invoices": ("invoices", """
        SELECT i.id AS _id, i.invoice_number, o.order_number, c.customer_number, i.status,
               i.total_amount, i.amount_paid, i.amount_refunded, i.amount_credited,
               i.reconciliation_status
        FROM invoices i JOIN orders o ON o.id = i.order_id
        JOIN customers c ON c.id = i.customer_id"""),
    "payments": ("payments", """
        SELECT p.id AS _id, p.payment_reference, c.customer_number, p.amount, p.status,
               p.allocated_amount, p.payer_name, p.method
        FROM payments p LEFT JOIN customers c ON c.id = p.customer_id"""),
    "payment_allocations": ("payment_allocations", """
        SELECT a.id AS _id, p.payment_reference, i.invoice_number, a.amount
        FROM payment_allocations a JOIN payments p ON p.id = a.payment_id
        JOIN invoices i ON i.id = a.invoice_id"""),
    "credit_notes": ("credit_notes", """
        SELECT cn.id AS _id, cn.credit_note_number, i.invoice_number, t.ticket_number,
               cn.amount, cn.status, cn.reason_code
        FROM credit_notes cn JOIN invoices i ON i.id = cn.invoice_id
        LEFT JOIN support_tickets t ON t.id = cn.source_ticket_id"""),
    "refund_requests": ("refund_requests", """
        SELECT r.id AS _id, r.refund_number, i.invoice_number, t.ticket_number, r.amount,
               r.status, r.reason_code
        FROM refund_requests r JOIN invoices i ON i.id = r.invoice_id
        LEFT JOIN support_tickets t ON t.id = r.ticket_id"""),
    "gateway_payouts": (None, """
        SELECT g.refund_number, g.amount, g.status FROM sim_gateway_payouts g"""),
    "escalations": ("escalations", """
        SELECT e.id AS _id, e.reason_code, e.entity_type, e.entity_id, e.assigned_role,
               e.status
        FROM escalations e"""),
    # approval_requests has UUID keys and the base world holds none: every row is new.
    "approval_requests": (None, """
        SELECT a.action_type, a.entity_type, a.entity_id, a.status, a.amount,
               req.email AS requested_by, dec.email AS decided_by
        FROM approval_requests a JOIN users req ON req.id = a.requested_by_user_id
        LEFT JOIN users dec ON dec.id = a.decided_by_user_id"""),
    "tool_executions": ("tool_executions", """
        SELECT x.id AS _id, x.tool_name, x.status, x.error_code, u.email AS actor
        FROM tool_executions x JOIN users u ON u.id = x.actor_user_id"""),
}


def rows(session: Session, entity: str, baseline: dict[str, int] | None = None
         ) -> list[dict[str, Any]]:
    """All rows of a view, each with a ``new`` flag (True when created after the baseline)."""
    if entity not in VIEWS:
        raise KeyError(f"unknown entity view {entity!r}; known: {sorted(VIEWS)}")
    table, sql = VIEWS[entity]
    out = []
    for r in session.execute(text(sql)).mappings():
        row = dict(r)
        rid = row.pop("_id", None)
        row["new"] = True if table is None or baseline is None \
            else rid is not None and rid > baseline.get(table, 0)
        out.append(row)
    return out
