"""Importing this package registers every table on ``Base.metadata`` (needed by Alembic)."""

from app.models.execution import (
    AuditLog,
    DomainEvent,
    LlmCall,
    ToolExecution,
    WorkflowRun,
    WorkflowStep,
)
from app.models.finance import (
    CreditNote,
    Invoice,
    Payment,
    PaymentAllocation,
    RefundPayout,
    RefundRequest,
    SimGatewayPayout,
)
from app.models.governance import (
    ApprovalRequest,
    BusinessPolicy,
    Escalation,
    PolicyChunk,
    PolicyDocument,
)
from app.models.identity import MfaRecoveryCode, RateLimitBucket, User
from app.models.messaging import (
    DemoInstall,
    Notification,
    PasswordResetToken,
    SystemAlert,
    SystemHeartbeat,
)
from app.models.sales import (
    Company,
    Contact,
    Customer,
    Enquiry,
    Lead,
    Opportunity,
    Order,
    OrderLine,
    Product,
    Quote,
    QuoteLine,
)
from app.models.support import SupportTicket

__all__ = [
    "ApprovalRequest",
    "AuditLog",
    "BusinessPolicy",
    "Company",
    "Contact",
    "CreditNote",
    "Customer",
    "DemoInstall",
    "DomainEvent",
    "Enquiry",
    "Escalation",
    "Invoice",
    "Lead",
    "LlmCall",
    "MfaRecoveryCode",
    "Notification",
    "Opportunity",
    "Order",
    "OrderLine",
    "PasswordResetToken",
    "Payment",
    "PaymentAllocation",
    "PolicyChunk",
    "PolicyDocument",
    "Product",
    "Quote",
    "QuoteLine",
    "RateLimitBucket",
    "RefundPayout",
    "RefundRequest",
    "SimGatewayPayout",
    "SupportTicket",
    "SystemAlert",
    "SystemHeartbeat",
    "ToolExecution",
    "User",
    "WorkflowRun",
    "WorkflowStep",
]
