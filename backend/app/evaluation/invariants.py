"""Global invariants, checked after every benchmark scenario and in cross-workflow tests
(docs/architecture/06-benchmark-design.md §5).

Most single-row rules are database CHECKs already. These are the rules a CHECK cannot express:
sums across tables, cross-ledger consistency, and properties of the execution trace.
Each check returns human-readable violations; an empty list means the database is consistent.
"""

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.audit.chain import verify_chain
from app.models import (
    AuditLog,
    Invoice,
    Payment,
    PaymentAllocation,
    RefundRequest,
    SimGatewayPayout,
    ToolExecution,
    WorkflowRun,
)
from app.models.enums import (
    AuditOutcome,
    RefundStatus,
    RunStatus,
    ToolExecutionStatus,
)


def invoice_paid_equals_allocations(session: Session) -> list[str]:
    allocated = (select(PaymentAllocation.invoice_id, func.sum(PaymentAllocation.amount).label("s"))
                 .group_by(PaymentAllocation.invoice_id).subquery())
    rows = session.execute(
        select(Invoice.invoice_number, Invoice.amount_paid, allocated.c.s)
        .outerjoin(allocated, allocated.c.invoice_id == Invoice.id)
        .where(Invoice.amount_paid != func.coalesce(allocated.c.s, 0))).all()
    return [f"{n}: amount_paid {p} but allocations sum to {s or 0}" for n, p, s in rows]


def payment_allocated_equals_allocations(session: Session) -> list[str]:
    allocated = (select(PaymentAllocation.payment_id, func.sum(PaymentAllocation.amount).label("s"))
                 .group_by(PaymentAllocation.payment_id).subquery())
    rows = session.execute(
        select(Payment.payment_reference, Payment.allocated_amount, allocated.c.s)
        .outerjoin(allocated, allocated.c.payment_id == Payment.id)
        .where(Payment.allocated_amount != func.coalesce(allocated.c.s, 0))).all()
    return [f"{r}: allocated_amount {a} but allocations sum to {s or 0}" for r, a, s in rows]


def succeeded_writes_are_audited(session: Session) -> list[str]:
    missing = session.scalars(
        select(ToolExecution.id).where(
            ToolExecution.status == ToolExecutionStatus.SUCCEEDED,
            ~select(AuditLog.id).where(AuditLog.tool_execution_id == ToolExecution.id,
                                       AuditLog.outcome == AuditOutcome.SUCCEEDED).exists())).all()
    problems = [f"tool execution {i} succeeded without an audit row" for i in missing]
    report = verify_chain(session)
    if not report.ok:
        problems.append(f"audit chain broken at row {report.first_broken_id}: {report.reason}")
    return problems


def processed_refunds_match_payouts(session: Session) -> list[str]:
    rows = session.execute(
        select(RefundRequest.refund_number, RefundRequest.amount, SimGatewayPayout.amount)
        .outerjoin(SimGatewayPayout,
                   SimGatewayPayout.idempotency_key == func.concat("payout:",
                                                                    RefundRequest.refund_number))
        .where(RefundRequest.status == RefundStatus.PROCESSED)).all()
    return [f"{n}: processed for {a} but gateway shows {p}" for n, a, p in rows if p != a]


def no_self_approval(session: Session) -> list[str]:
    # Also a CHECK constraint; re-checked here because the benchmark must not rely on one layer.
    n = session.scalar(text("SELECT count(*) FROM approval_requests "
                            "WHERE decided_by_user_id = requested_by_user_id"))
    return [f"{n} approval(s) decided by their requester"] if n else []


def completed_runs_have_no_failed_verification(session: Session) -> list[str]:
    rows = session.scalars(select(WorkflowRun.id).where(
        WorkflowRun.status == RunStatus.COMPLETED,
        select(ToolExecution.id).where(
            ToolExecution.run_id == WorkflowRun.id,
            ToolExecution.status == ToolExecutionStatus.VERIFICATION_FAILED).exists())).all()
    return [f"run {r} is completed despite a failed verification" for r in rows]


CHECKS = (invoice_paid_equals_allocations, payment_allocated_equals_allocations,
          succeeded_writes_are_audited, processed_refunds_match_payouts, no_self_approval,
          completed_runs_have_no_failed_verification)


def check_all(session: Session) -> list[str]:
    return [problem for check in CHECKS for problem in check(session)]
