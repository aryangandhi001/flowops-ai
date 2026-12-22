"""Enumerations for every status/category column.

Values (not member names) are stored in the database, so renaming a Python member never changes
stored data. Allowed *transitions* between statuses live in each domain's ``states.py`` (Phase 3);
these classes only define the allowed *values*.
"""

from enum import StrEnum

# --- Sales ---------------------------------------------------------------------------------

class LeadStatus(StrEnum):
    NEW = "new"
    QUALIFIED = "qualified"
    DISQUALIFIED = "disqualified"
    CONVERTED = "converted"


class OpportunityStage(StrEnum):
    PROSPECTING = "prospecting"
    QUOTED = "quoted"
    WON = "won"
    LOST = "lost"


class QuoteStatus(StrEnum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    ACCEPTED = "accepted"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"


class EnquiryStatus(StrEnum):
    """A message from the public website form (services/sales/enquiries.py)."""

    RECEIVED = "received"              # stored; the worker has not looked at it yet
    QUOTE_DRAFTED = "quote_drafted"    # lead + draft quote exist; a person reviews and issues it
    NEEDS_REVIEW = "needs_review"      # held: a person decides (see EnquiryReview)
    QUARANTINED = "quarantined"        # the hidden form field was filled in: probably a bot
    CLOSED = "closed"                  # a person closed it without a (further) quote


class EnquiryReview(StrEnum):
    """Why an enquiry waits for a person instead of becoming a lead by itself."""

    POSSIBLE_DUPLICATE = "possible_duplicate"        # the name resembles an existing company
    EXISTING_COMPANY = "existing_company"            # same name, sender not proven to belong to it
    KNOWN_CONTACT = "known_contact"                  # the email is another company's contact
    COMPANY_UNCLEAR = "company_unclear"              # no usable company name
    OPEN_LEAD = "open_lead"                          # already an open lead or deal for this product
    PRODUCT_UNAVAILABLE = "product_unavailable"      # deactivated between sending and processing
    BELOW_MINIMUM_SCORE = "below_minimum_score"      # policy sales.lead_min_qualification_score


class OrderType(StrEnum):
    STANDARD = "standard"
    REPLACEMENT = "replacement"


class OrderStatus(StrEnum):
    CREATED = "created"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


# --- Support -------------------------------------------------------------------------------

class TicketChannel(StrEnum):
    EMAIL = "email"
    PORTAL = "portal"
    PHONE = "phone"
    API = "api"


class TicketCategory(StrEnum):
    DAMAGED_ITEM = "damaged_item"
    WRONG_ITEM = "wrong_item"
    MISSING_ITEM = "missing_item"
    LATE_DELIVERY = "late_delivery"
    BILLING_DISPUTE = "billing_dispute"
    REFUND_REQUEST = "refund_request"
    GENERAL_INQUIRY = "general_inquiry"


class TicketPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class TicketStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    PENDING_APPROVAL = "pending_approval"
    RESOLVED = "resolved"
    ESCALATED = "escalated"
    CLOSED = "closed"


class ResolutionType(StrEnum):
    REPLACEMENT = "replacement"
    REFUND = "refund"
    CREDIT_NOTE = "credit_note"
    INFORMATION = "information"
    NO_ACTION = "no_action"
    ESCALATED = "escalated"


# --- Finance -------------------------------------------------------------------------------

class InvoiceStatus(StrEnum):
    ISSUED = "issued"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"            # "settled": outstanding is zero (by payment and/or credit)
    VOID = "void"


class InvoiceKind(StrEnum):
    ORDER = "order"                        # issued by FlowOps for an order
    OPENING_BALANCE = "opening_balance"    # still open in the accounting software at go-live


class ReconciliationStatus(StrEnum):
    UNRECONCILED = "unreconciled"
    RECONCILED = "reconciled"
    NEEDS_REVIEW = "needs_review"


class PaymentMethod(StrEnum):
    BANK_TRANSFER = "bank_transfer"
    UPI = "upi"
    CARD = "card"
    CHEQUE = "cheque"


class PaymentStatus(StrEnum):
    UNMATCHED = "unmatched"
    PARTIALLY_ALLOCATED = "partially_allocated"
    ALLOCATED = "allocated"
    FLAGGED_DUPLICATE = "flagged_duplicate"
    NEEDS_REVIEW = "needs_review"


class CreditNoteStatus(StrEnum):
    ISSUED = "issued"
    VOID = "void"


class RefundStatus(StrEnum):
    REQUESTED = "requested"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    PROCESSING = "processing"
    PROCESSED = "processed"
    REJECTED = "rejected"
    FAILED = "failed"


class GatewayPayoutStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class PayoutMethod(StrEnum):
    """How finance paid a refund from the bank (manual payout mode, gap P2)."""
    NEFT = "neft"
    RTGS = "rtgs"
    IMPS = "imps"
    UPI = "upi"
    CHEQUE = "cheque"
    OTHER = "other"


class NotificationStatus(StrEnum):
    """An outgoing email (Phase 12, gap P5): pending -> sent, or failed (retried) -> dead."""
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    DEAD = "dead"


# --- Governance ----------------------------------------------------------------------------

class PolicyDomain(StrEnum):
    SALES = "sales"
    SUPPORT = "support"
    FINANCE = "finance"
    CUSTOMER = "customer"
    APPROVALS = "approvals"


class TrustLevel(StrEnum):
    REVIEWED_INTERNAL = "reviewed_internal"
    UNREVIEWED = "unreviewed"


class ApprovalActionType(StrEnum):
    QUOTE_DISCOUNT = "quote.discount"
    REFUND_PROCESS = "refund.process"
    CREDIT_NOTE_ISSUE = "credit_note.issue"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    EXECUTED = "executed"
    CANCELLED = "cancelled"


class EscalationReason(StrEnum):
    AMBIGUOUS_MATCH = "ambiguous_match"
    MISSING_INFORMATION = "missing_information"
    POSSIBLE_DUPLICATE = "possible_duplicate"
    SUSPECTED_DUPLICATE_PAYMENT = "suspected_duplicate_payment"
    LOW_CONFIDENCE = "low_confidence"
    LLM_OUTPUT_INVALID = "llm_output_invalid"
    LLM_UNAVAILABLE = "llm_unavailable"
    TOOL_FAILURE = "tool_failure"
    RETRY_EXHAUSTED = "retry_exhausted"
    VERIFICATION_FAILED = "verification_failed"
    SUSPICIOUS_INPUT = "suspicious_input"
    EVENT_DEAD_LETTERED = "event_dead_lettered"
    PAYOUT_OVERDUE = "payout_overdue"          # manual payout mode: approved, not paid (0005)


class EscalationStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


# --- Execution and observability -----------------------------------------------------------

class SystemConfig(StrEnum):
    DETERMINISTIC = "deterministic"   # Config A
    BASIC_LLM = "basic_llm"           # Config B
    FLOWOPS = "flowops"               # Config C
    DIRECT = "direct"                 # UI direct action (single-step run)


class RunChannel(StrEnum):
    API = "api"
    UI = "ui"
    BENCHMARK = "benchmark"
    EVENT = "event"


class WorkflowType(StrEnum):
    SALES = "sales"
    SUPPORT = "support"
    FINANCE = "finance"
    CROSS = "cross"


class RunStatus(StrEnum):
    RECEIVED = "received"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    NEEDS_CLARIFICATION = "needs_clarification"
    ESCALATED = "escalated"
    REJECTED = "rejected"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_RUN_STATUSES = frozenset({
    RunStatus.COMPLETED, RunStatus.NEEDS_CLARIFICATION, RunStatus.ESCALATED,
    RunStatus.REJECTED, RunStatus.FAILED, RunStatus.CANCELLED,
})


class StepStatus(StrEnum):
    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    INTERRUPTED = "interrupted"


class ToolExecutionStatus(StrEnum):
    REJECTED_UNKNOWN_TOOL = "rejected_unknown_tool"
    VALIDATION_FAILED = "validation_failed"
    UNAUTHORIZED = "unauthorized"
    POLICY_DENIED = "policy_denied"
    APPROVAL_REQUIRED = "approval_required"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    VERIFICATION_FAILED = "verification_failed"


class LlmPurpose(StrEnum):
    UNDERSTAND = "understand"
    SELECT = "select"
    DISAMBIGUATE = "disambiguate"
    EXPLAIN = "explain"
    TOOL_LOOP = "tool_loop"


class LlmCallStatus(StrEnum):
    OK = "ok"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    INVALID_OUTPUT = "invalid_output"
    PROVIDER_ERROR = "provider_error"
    REFUSED = "refused"


class EventStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"
    DEAD = "dead"


class ActorType(StrEnum):
    USER = "user"
    SYSTEM = "system"
    WORKFLOW = "workflow"


class AuditOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"
