"""What an approval is about, in the words people use (numbers and the company). Shared by the
approvals API and the email planner."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ApprovalRequest,
    Company,
    Customer,
    Invoice,
    Opportunity,
    Quote,
    RefundRequest,
)


def approval_subject(session: Session, a: ApprovalRequest) -> str | None:
    if a.entity_type == "refund_request":
        row = session.execute(
            select(RefundRequest.refund_number, Invoice.invoice_number, Company.name)
            .join(Invoice, RefundRequest.invoice_id == Invoice.id)
            .join(Customer, Invoice.customer_id == Customer.id)
            .join(Company, Customer.company_id == Company.id)
            .where(RefundRequest.id == a.entity_id)).first()
        return f"Refund {row[0]} · {row[1]} · {row[2]}" if row else None
    if a.entity_type == "quote":
        quote = session.execute(
            select(Quote.quote_number, Company.name)
            .join(Opportunity, Quote.opportunity_id == Opportunity.id)
            .join(Company, Opportunity.company_id == Company.id)
            .where(Quote.id == a.entity_id)).first()
        return f"Quote {quote[0]} · {quote[1]}" if quote else None
    if a.entity_type == "invoice":
        invoice = session.execute(
            select(Invoice.invoice_number, Company.name)
            .join(Customer, Invoice.customer_id == Customer.id)
            .join(Company, Customer.company_id == Company.id)
            .where(Invoice.id == a.entity_id)).first()
        return f"Credit note on {invoice[0]} · {invoice[1]}" if invoice else None
    return None
