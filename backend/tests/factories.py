"""Test data factories.

Each ``make_*`` inserts one **valid** row (creating any parents it needs) and returns it.
Keyword arguments override individual columns, so a test states only the field it cares about:

    make_invoice(db, amount_refunded=Decimal("100"))   # everything else is valid

Parents are only created when the caller did not supply the foreign key.
"""

import datetime as dt
import itertools
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import Role
from app.models import (
    ApprovalRequest,
    AuditLog,
    BusinessPolicy,
    Company,
    Contact,
    CreditNote,
    Customer,
    DomainEvent,
    Enquiry,
    Escalation,
    Invoice,
    Lead,
    LlmCall,
    Notification,
    Opportunity,
    Order,
    OrderLine,
    Payment,
    PaymentAllocation,
    Product,
    Quote,
    QuoteLine,
    RefundPayout,
    RefundRequest,
    SimGatewayPayout,
    SupportTicket,
    ToolExecution,
    User,
    WorkflowRun,
    WorkflowStep,
)
from app.models.enums import (
    ActorType,
    ApprovalActionType,
    AuditOutcome,
    EscalationReason,
    GatewayPayoutStatus,
    LlmCallStatus,
    LlmPurpose,
    OrderType,
    PaymentMethod,
    PayoutMethod,
    PolicyDomain,
    RunChannel,
    StepStatus,
    SystemConfig,
    TicketChannel,
    ToolExecutionStatus,
)

_n = itertools.count(1)
NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)
SHA = "a" * 64
D = Decimal


def unique() -> int:
    return next(_n)


def sha(seed: int | None = None) -> str:
    return f"{seed if seed is not None else unique():064x}"


def _add(s: Session, row: Any) -> Any:
    s.add(row)
    s.flush()
    return row


def user_id(s: Session, email: str = "support.agent1@flowops.local") -> int:
    return int(s.scalars(select(User.id).where(User.email == email)).one())


def product(s: Session, sku: str = "HW-SCN") -> Product:
    return s.scalars(select(Product).where(Product.sku == sku)).one()


def make_user(s: Session, **o: Any) -> User:
    i = unique()
    return _add(s, User(**{"email": f"user{i}@test.local", "display_name": f"User {i}",  # type: ignore[no-any-return]
                           "role": Role.SUPPORT_AGENT} | o))


def make_company(s: Session, **o: Any) -> Company:
    i = unique()
    return _add(s, Company(**{"name": f"Test Company {i}", "normalized_name": f"test company {i}",  # type: ignore[no-any-return]
                              "domain": f"company{i}.example"} | o))


def make_contact(s: Session, **o: Any) -> Contact:
    i = unique()
    if "company_id" not in o:
        o["company_id"] = make_company(s).id
    values = {"full_name": f"Contact {i}", "email": f"contact{i}@company.example"}
    return _add(s, Contact(**values | o))  # type: ignore[no-any-return]


def make_product(s: Session, **o: Any) -> Product:
    i = unique()
    values = {"sku": f"SKU-{i}", "name": f"Product {i}", "unit_price": D("100.00")}
    return _add(s, Product(**values | o))  # type: ignore[no-any-return]


def make_customer(s: Session, **o: Any) -> Customer:
    if "company_id" not in o:
        o["company_id"] = make_company(s).id
    return _add(s, Customer(**o))  # type: ignore[no-any-return]


def make_lead(s: Session, **o: Any) -> Lead:
    if "company_id" not in o:
        o["company_id"] = make_company(s).id
    return _add(s, Lead(**{"product_id": product(s).id, "source": "test",  # type: ignore[no-any-return]
                           "created_by": user_id(s, "sales.rep1@flowops.local")} | o))


def make_enquiry(s: Session, **o: Any) -> Enquiry:
    n = unique()
    return _add(s, Enquiry(**{
        "reference": f"ENQ-TEST-{n:04d}"[:13], "contact_name": "Leela Fernandes",
        "company_name": f"Enquiry Co {n}", "email": f"visitor{n}@enquiry.example",
        "message": "", "product_id": product(s).id, "quantity": 1,
        "received_at": dt.datetime.now(dt.UTC)} | o))


def make_opportunity(s: Session, **o: Any) -> Opportunity:
    if "lead_id" not in o:
        lead = make_lead(s)
        o["lead_id"] = lead.id
        o.setdefault("company_id", lead.company_id)
    elif "company_id" not in o:
        o["company_id"] = s.get_one(Lead, o["lead_id"]).company_id
    return _add(s, Opportunity(**{"owner_id": user_id(s, "sales.rep1@flowops.local")} | o))  # type: ignore[no-any-return]


def make_quote(s: Session, **o: Any) -> Quote:
    """Valid quote: subtotal 1000, no discount, 18% tax, total 1180."""
    if "opportunity_id" not in o:
        o["opportunity_id"] = make_opportunity(s).id
    return _add(s, Quote(**{  # type: ignore[no-any-return]
        "subtotal": D("1000.00"), "discount_pct": D("0"), "discount_amount": D("0"),
        "tax_rate": D("0.18"), "tax_amount": D("180.00"), "total": D("1180.00"),
        "valid_until": dt.date(2026, 11, 20),
        "created_by": user_id(s, "sales.rep1@flowops.local")} | o))


def make_quote_line(s: Session, **o: Any) -> QuoteLine:
    if "quote_id" not in o:
        o["quote_id"] = make_quote(s).id
    return _add(s, QuoteLine(**{"product_id": product(s).id, "quantity": 2,  # type: ignore[no-any-return]
                                "unit_price": D("500.00"), "line_total": D("1000.00")} | o))


def make_order(s: Session, **o: Any) -> Order:
    """Valid standard order: subtotal 1000, tax 180, total 1180, status created."""
    if "customer_id" not in o:
        o["customer_id"] = make_customer(s).id
    return _add(s, Order(**{  # type: ignore[no-any-return]
        "subtotal": D("1000.00"), "tax_amount": D("180.00"), "total_amount": D("1180.00"),
        "created_by": user_id(s, "sales.rep1@flowops.local")} | o))


def make_replacement_order(s: Session, **o: Any) -> Order:
    if "parent_order_id" not in o:
        parent = make_order(s)
        o["parent_order_id"] = parent.id
        o.setdefault("customer_id", parent.customer_id)
    if "source_ticket_id" not in o:
        o["source_ticket_id"] = make_ticket(s, order_id=o["parent_order_id"]).id
    return make_order(s, **{"order_type": OrderType.REPLACEMENT, "subtotal": D("0"),
                            "tax_amount": D("0"), "total_amount": D("0")} | o)


def make_order_line(s: Session, **o: Any) -> OrderLine:
    if "order_id" not in o:
        o["order_id"] = make_order(s).id
    return _add(s, OrderLine(**{"product_id": product(s).id, "quantity": 2,  # type: ignore[no-any-return]
                                "unit_price": D("500.00"), "line_total": D("1000.00")} | o))


def make_ticket(s: Session, **o: Any) -> SupportTicket:
    return _add(s, SupportTicket(**{  # type: ignore[no-any-return]
        "channel": TicketChannel.EMAIL, "subject": "Test ticket", "description": "Something broke.",
        "created_by": user_id(s)} | o))


def make_invoice(s: Session, **o: Any) -> Invoice:
    """Valid unpaid invoice for 1180 (status issued)."""
    if "order_id" not in o:
        order = make_order(s)
        o["order_id"] = order.id
        o.setdefault("customer_id", order.customer_id)
    elif o["order_id"] is None:                     # an opening balance: no FlowOps order
        o.setdefault("customer_id", make_customer(s).id)
    elif "customer_id" not in o:
        o["customer_id"] = s.get_one(Order, o["order_id"]).customer_id
    return _add(s, Invoice(**{  # type: ignore[no-any-return]
        "issue_date": dt.date(2026, 10, 1), "due_date": dt.date(2026, 10, 31),
        "subtotal": D("1000.00"), "tax_amount": D("180.00"), "total_amount": D("1180.00")} | o))


def make_payment(s: Session, **o: Any) -> Payment:
    return _add(s, Payment(**{  # type: ignore[no-any-return]
        "payment_reference": f"TEST-PAY-{unique()}", "amount": D("1180.00"), "received_at": NOW,
        "payer_name": "Test Payer", "method": PaymentMethod.BANK_TRANSFER} | o))


def make_allocation(s: Session, **o: Any) -> PaymentAllocation:
    if "payment_id" not in o:
        o["payment_id"] = make_payment(s).id
    if "invoice_id" not in o:
        o["invoice_id"] = make_invoice(s).id
    return _add(s, PaymentAllocation(**{"amount": D("100.00")} | o))  # type: ignore[no-any-return]


def make_refund(s: Session, **o: Any) -> RefundRequest:
    if "invoice_id" not in o:
        o["invoice_id"] = make_invoice(s).id
    return _add(s, RefundRequest(**{"amount": D("100.00"), "reason_code": "damaged_item",  # type: ignore[no-any-return]
                                    "requested_by": user_id(s)} | o))


def make_credit_note(s: Session, **o: Any) -> CreditNote:
    if "invoice_id" not in o:
        o["invoice_id"] = make_invoice(s).id
    return _add(s, CreditNote(**{"amount": D("100.00"), "reason_code": "goodwill",  # type: ignore[no-any-return]
                                 "created_by": user_id(s)} | o))


def make_payout(s: Session, **o: Any) -> SimGatewayPayout:
    i = unique()
    return _add(s, SimGatewayPayout(**{  # type: ignore[no-any-return]
        "idempotency_key": f"payout:RF-T{i}", "refund_number": f"RF-T{i}", "amount": D("100.00"),
        "status": GatewayPayoutStatus.SUCCEEDED, "gateway_reference": f"GW-{i}"} | o))


def make_refund_payout(s: Session, **o: Any) -> RefundPayout:
    """A bank payout recorded for a refund (manual payout mode)."""
    if "refund_request_id" not in o:
        o["refund_request_id"] = make_refund(s).id
    return _add(s, RefundPayout(**{  # type: ignore[no-any-return]
        "reference": f"UTR{unique():012d}", "method": PayoutMethod.NEFT, "amount": D("100.00"),
        "paid_on": dt.date(2026, 10, 20), "recorded_by": user_id(s)} | o))


def make_notification(s: Session, **o: Any) -> Notification:
    return _add(s, Notification(**{  # type: ignore[no-any-return]
        "kind": "test", "dedupe_key": f"test:{unique()}", "recipient_email": "x@test.local",
        "subject": "Test", "body_text": "Hello", "body_html": "<p>Hello</p>"} | o))


def make_policy(s: Session, **o: Any) -> BusinessPolicy:
    return _add(s, BusinessPolicy(**{  # type: ignore[no-any-return]
        "policy_key": f"test.policy_{unique()}", "version": 1, "domain": PolicyDomain.SALES,
        "description": "test policy", "parameters": {"value": 1}, "is_active": True} | o))


def make_run(s: Session, **o: Any) -> WorkflowRun:
    return _add(s, WorkflowRun(**{  # type: ignore[no-any-return]
        "request_hash": SHA, "actor_user_id": user_id(s), "system_config": SystemConfig.FLOWOPS,
        "channel": RunChannel.API, "request_text": "test request"} | o))


def make_step(s: Session, **o: Any) -> WorkflowStep:
    if "run_id" not in o:
        o["run_id"] = make_run(s).id
    return _add(s, WorkflowStep(**{"seq": 1, "node": "validate_input",  # type: ignore[no-any-return]
                                   "status": StepStatus.SUCCEEDED} | o))


def make_tool_execution(s: Session, **o: Any) -> ToolExecution:
    if "run_id" not in o:
        o["run_id"] = make_run(s).id
    return _add(s, ToolExecution(**{  # type: ignore[no-any-return]
        "tool_name": "create_ticket", "actor_user_id": user_id(s), "idempotency_key": sha(),
        "args_redacted": {}, "args_hash": SHA, "status": ToolExecutionStatus.SUCCEEDED} | o))


def make_llm_call(s: Session, **o: Any) -> LlmCall:
    return _add(s, LlmCall(**{  # type: ignore[no-any-return]
        "provider": "scripted", "model": "test-model", "purpose": LlmPurpose.UNDERSTAND,
        "prompt_version": "v1", "latency_ms": 10, "status": LlmCallStatus.OK,
        "request_hash": SHA} | o))


def make_event(s: Session, **o: Any) -> DomainEvent:
    return _add(s, DomainEvent(**{"event_type": "order.created", "aggregate_type": "order",  # type: ignore[no-any-return]
                                  "aggregate_id": 1, "payload": {},
                                  "available_at": NOW} | o))


def make_approval(s: Session, **o: Any) -> ApprovalRequest:
    """Valid *pending* approval requested by support.agent1 for finance_manager."""
    return _add(s, ApprovalRequest(**{  # type: ignore[no-any-return]
        "id": uuid.uuid4(), "action_type": ApprovalActionType.REFUND_PROCESS,
        "entity_type": "refund_request", "entity_id": unique(), "payload": {"amount": "100.00"},
        "payload_hash": sha(), "amount": D("100.00"), "reason": "above auto-approve limit",
        "policy_refs": ["support.refund_auto_approve_limit_inr@1"],
        "required_role": Role.FINANCE_MANAGER, "requested_by_user_id": user_id(s),
        "expires_at": NOW + dt.timedelta(hours=72)} | o))


def make_escalation(s: Session, **o: Any) -> Escalation:
    return _add(s, Escalation(**{  # type: ignore[no-any-return]
        "entity_type": "support_ticket", "entity_id": str(unique()),
        "reason_code": EscalationReason.AMBIGUOUS_MATCH,
        "assigned_role": Role.FINANCE_MANAGER} | o))


def make_audit(s: Session, **o: Any) -> AuditLog:
    return _add(s, AuditLog(**{  # type: ignore[no-any-return]
        "actor_type": ActorType.USER, "actor_user_id": user_id(s), "action": "test.action",
        "entity_type": "test", "entity_id": "1", "outcome": AuditOutcome.SUCCEEDED,
        "row_hash": sha()} | o))
