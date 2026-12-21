"""Read models for the API (Phase 8): what the dashboard reads, typed for OpenAPI.

The frontend's TypeScript types are generated from these (``openapi-typescript``), so a field
renamed here breaks the frontend build instead of silently showing blanks. Money is a **string**
(``04`` §1): JavaScript would otherwise parse ``"12500.10"`` into a float.
"""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

Money = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]
Json = dict[str, Any]


class _Row(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    """Keyset page: pass ``next_cursor`` back as ``cursor`` for the next (older) page."""

    items: list[T]
    next_cursor: str | None


# --- workflow runs ------------------------------------------------------------------------------

class RunSummary(_Row):
    id: uuid.UUID
    status: str
    system_config: str
    workflow_type: str | None
    intent: str | None
    outcome: Json | None
    error_code: str | None
    started_at: dt.datetime
    finished_at: dt.datetime | None
    request_text: str


class StepView(BaseModel):
    seq: int
    node: str
    status: str
    input: Json | None
    output: Json | None
    duration_ms: int | None


class ToolExecutionView(BaseModel):
    id: int
    tool: str
    status: str
    error_code: str | None
    args: Json | None
    result: Json | None
    policy: Json | None


class RunApprovalView(BaseModel):
    id: uuid.UUID
    status: str
    action_type: str
    amount: str | None


class RunEscalationView(BaseModel):
    id: int
    reason_code: str
    assigned_role: str
    status: str


class RunDetail(RunSummary):
    steps: list[StepView]
    tool_executions: list[ToolExecutionView]
    approvals: list[RunApprovalView]
    escalations: list[RunEscalationView]


# --- approvals ----------------------------------------------------------------------------------

class ApprovalView(BaseModel):
    id: uuid.UUID
    status: str
    action_type: str
    entity_type: str
    entity_id: int
    amount: str | None
    reason: str | None
    policy_refs: list[Any] | Json | None
    payload: Json | None
    required_role: str
    requested_by_user_id: int | None
    requested_by_run_id: uuid.UUID | None
    decided_by_user_id: int | None
    requested_by_name: str | None = None
    decided_by_name: str | None = None
    subject: str | None = None          # "Refund RF-1003 · INV-1004 · Orion Logistics"
    decided_at: dt.datetime | None
    expires_at: dt.datetime | None
    executed_at: dt.datetime | None


class ResumedRun(BaseModel):
    id: uuid.UUID
    status: str
    outcome: Json | None


class DecisionResult(ApprovalView):
    run: ResumedRun | None = None


# --- master data (Phase 11) ---------------------------------------------------------------------

class ProductRow(_Row):
    id: int
    sku: str
    name: str
    unit_price: Money
    is_physical: bool
    is_active: bool
    created_at: dt.datetime
    updated_at: dt.datetime


class CompanyRow(BaseModel):
    id: int
    name: str
    domain: str | None
    industry: str | None
    customer_number: str | None
    payment_terms_days: int | None
    credit_hold: bool | None
    contact_count: int
    created_at: dt.datetime


class ContactRow(_Row):
    id: int
    company_id: int
    full_name: str
    email: str
    phone: str | None
    title: str | None
    erased_at: dt.datetime | None = None


class CustomerInfo(_Row):
    customer_number: str
    payment_terms_days: int
    credit_hold: bool
    billing_contact_id: int | None


class ImportRequest(BaseModel):
    """A spreadsheet saved as CSV (UTF-8, first row = column names), sent as text."""

    csv: str = Field(min_length=1, max_length=1_000_000)
    allow_similar: bool = False          # companies: "these are different companies"


class ImportProblem(BaseModel):
    row: int                             # 1 = the first row under the header
    key: str
    errors: list[str]


class ImportPreview(BaseModel):
    kind: str
    rows: int
    valid: int
    problems: list[ImportProblem]
    summary: Json


class SearchHit(BaseModel):
    kind: str                            # company, order, invoice, ticket, quote, refund, product
    key: str                             # what the dashboard links with (number, id or SKU)
    label: str
    detail: str | None


# --- domain lists -------------------------------------------------------------------------------

class LeadRow(_Row):
    id: int
    company: str
    product_sku: str | None
    quantity: int | None
    budget_amount: Money | None
    source: str
    status: str
    qualification_score: int | None
    created_at: dt.datetime


class EnquiryRow(BaseModel):
    """A website enquiry as the sales team sees it (``enquiry.read``)."""

    id: int
    reference: str
    contact_name: str
    company_name: str
    product_sku: str
    product_name: str
    quantity: int
    status: str
    review_reason: str | None
    company_id: int | None
    lead_id: int | None
    quote_number: str | None
    received_at: dt.datetime
    cleared_at: dt.datetime | None


class EnquiryCandidate(BaseModel):
    company_id: int
    name: str
    customer_number: str | None


class EnquiryDetail(EnquiryRow):
    email: str | None
    phone: str | None
    message: str
    candidates: list[EnquiryCandidate]      # companies it may belong to, while it waits


class OpportunityRow(_Row):
    id: int
    lead_id: int | None
    company: str
    stage: str
    expected_value: Money | None
    created_at: dt.datetime


class QuoteRow(_Row):
    id: int
    quote_number: str
    opportunity_id: int
    company: str
    status: str
    revision: int
    subtotal: Money
    discount_pct: Money
    total: Money
    valid_until: dt.date | None
    approval_request_id: uuid.UUID | None
    created_at: dt.datetime


class OrderRow(_Row):
    id: int
    order_number: str
    customer_number: str
    company: str
    order_type: str
    status: str
    total_amount: Money
    ordered_at: dt.datetime
    delivered_at: dt.datetime | None


class LineView(BaseModel):
    product_sku: str
    product_name: str
    quantity: int
    unit_price: Money
    line_total: Money


class QuoteDetail(QuoteRow):
    discount_amount: Money
    tax_amount: Money
    lines: list[LineView]
    order_number: str | None


class OrderDetail(OrderRow):
    subtotal: Money
    tax_amount: Money
    lines: list[LineView]
    quote_number: str | None
    invoice_number: str | None


class TicketRow(_Row):
    id: int
    ticket_number: str
    customer_number: str | None
    company: str | None = None
    order_number: str | None
    channel: str
    subject: str
    category: str | None
    priority: str
    status: str
    resolution_type: str | None
    created_at: dt.datetime
    resolved_at: dt.datetime | None


class InvoiceRow(_Row):
    id: int
    invoice_number: str
    order_number: str | None          # None for an opening balance (no FlowOps order)
    kind: str = "order"               # "opening_balance": imported from the accounting software
    external_number: str | None = None
    customer_number: str
    company: str
    status: str
    issue_date: dt.date
    due_date: dt.date
    total_amount: Money
    amount_paid: Money
    amount_refunded: Money
    amount_credited: Money
    outstanding: Money
    reconciliation_status: str


class RefundPayoutView(_Row):
    """A refund paid from the bank and recorded by finance (manual payout mode, gap P2)."""
    reference: str
    method: str
    amount: Money
    paid_on: dt.date
    note: str | None
    recorded_by_name: str
    created_at: dt.datetime


class RefundRow(_Row):
    id: int
    refund_number: str
    invoice_number: str
    customer_number: str
    company: str
    ticket_number: str | None
    amount: Money
    reason_code: str
    status: str
    gateway_reference: str | None
    failure_reason: str | None
    created_at: dt.datetime
    processed_at: dt.datetime | None
    # Manual payout mode: approved (processing) and nobody has recorded paying it from the bank.
    # Always false in simulated mode, where `processing` means the reconciler will finish it.
    awaiting_payout: bool = False
    payout: RefundPayoutView | None = None


class PaidWith(_Row):
    """A customer payment allocated to the refund's invoice: how the money came in, so finance
    can send the refund back the same way (bank transfer reference, UPI ID, cheque)."""
    payment_reference: str
    method: str
    payer_name: str
    amount: Money                 # the part allocated to this invoice
    received_at: dt.datetime


class RefundDetail(RefundRow):
    paid_with: list[PaidWith]


class CreditNoteRow(_Row):
    id: int
    credit_note_number: str
    invoice_number: str
    refund_number: str | None
    amount: Money
    reason_code: str
    status: str
    issued_at: dt.datetime


class EscalationRow(_Row):
    id: int
    workflow_run_id: uuid.UUID | None
    entity_type: str
    entity_id: str
    reason_code: str
    details: Json | None
    assigned_role: str
    status: str
    created_at: dt.datetime
    resolved_at: dt.datetime | None
    resolution_note: str | None


class CompanyDetail(CompanyRow):
    contacts: list[ContactRow]
    customer: CustomerInfo | None
    leads: list[LeadRow]
    quotes: list[QuoteRow]
    orders: list[OrderRow]
    invoices: list[InvoiceRow]
    tickets: list[TicketRow]


class AuditRow(_Row):
    id: int
    occurred_at: dt.datetime
    actor_type: str
    actor_user_id: int | None
    run_id: uuid.UUID | None
    action: str
    entity_type: str
    entity_id: str | None
    outcome: str
    policy_passed: bool | None
    approval_required: bool | None      # NULL for non-tool events (sign-in, user management)
    changes: Json | None
    actor_name: str | None = None       # the user's display name (read-time lookup)
    record_label: str | None = None     # business number or name of the record (INV-1006, ...)


class ChainReport(BaseModel):
    valid: bool
    rows_checked: int
    first_bad_id: int | None
    reason: str | None


# --- benchmark reports --------------------------------------------------------------------------

class Rate(BaseModel):
    value: float
    low: float
    high: float
    successes: int
    n: int
    text: str


class ReportSummary(BaseModel):
    id: str
    kind: str                     # "run" or "comparison"
    config: str | None
    split: str
    model: str | None
    k: int | None
    git_sha: str | None
    started_at: str | None
    partially_consumed: bool
    tsr: Rate | None
    pvr: Rate | None
    uca: int | None


class ScenarioRunRow(BaseModel):
    scenario_id: str
    attempt: int
    success: bool
    decision_expected: str | None
    decision_derived: str | None
    error_tag: str | None
    latency_s: float


class ReportDetail(ReportSummary):
    metrics: Json
    runs: list[ScenarioRunRow]
    comparison: Json | None


# --- operations ---------------------------------------------------------------------------------

class LlmCallsSummary(BaseModel):
    count: int
    latency_ms_p50: float | None
    latency_ms_p95: float | None
    cost_usd: str
    tokens: int
    by_purpose_status: list[Json]


class MetricsSummary(BaseModel):
    generated_at: dt.datetime
    runs: list[Json]
    tool_executions: list[Json]
    approvals: list[Json]
    escalations_open: list[Json]
    outbox: list[Json]
    llm_calls: LlmCallsSummary
    business_today: str | None = None     # the app clock's date in IST (the chart's last day)
    runs_by_day: list[Json] = []          # [{"day": "2026-11-20", "status": "completed", "n": 3}]


class DirectActionResult(BaseModel):
    """A UI form's write: one single-step run around one tool call (04 §2.3)."""

    run_id: uuid.UUID
    run_status: str
    tool: str
    status: str
    result: Json | None
    error_code: str | None
    detail: str | None
    approval_request_id: uuid.UUID | None
    policy: Json | None
    tool_execution_id: int | None
    replayed: bool
    errors: list[Json] | None = None



class HealthCheckView(BaseModel):
    key: str
    label: str
    ok: bool
    detail: str
    since: dt.datetime | None = None          # when the alert started, if it is firing


class DeadEmail(BaseModel):
    id: int
    kind: str
    recipient_email: str
    subject: str
    last_error: str | None
    updated_at: dt.datetime


class SystemStatus(BaseModel):
    """Admin > System health (Phase 12, gap P7)."""
    version: str
    payout_mode: str
    email_enabled: bool
    smtp_host: str | None
    webhook_configured: bool
    healthcheck_configured: bool
    last_backup_at: dt.datetime | None
    last_backup_file: str | None
    offsite_remote: str | None = None          # where encrypted copies go (bucket/path), if set
    last_offsite_at: dt.datetime | None = None
    last_retention_at: dt.datetime | None = None     # nightly clean-up of old free text
    retention_cleared: dict[str, int] = Field(default_factory=dict)
    worker_last_seen: dt.datetime | None
    checks: list[HealthCheckView]
    dead_emails: list[DeadEmail]
