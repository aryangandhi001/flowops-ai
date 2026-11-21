"""Read endpoints for the dashboard (``04`` §2.2-2.6; Phase 8).

Reads only: every write still goes through a workflow run or a direct action (the ToolExecutor).
Lists are newest first with keyset pagination: ``?limit=&cursor=`` returns ``next_cursor``,
the cursor for the next (older) page. Offset pagination would skip or repeat rows when new ones
arrive. Integer-keyed tables use the id as the cursor; workflow runs (UUID keys) use
``started_at|id``.
"""

import datetime as dt
import json
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import aliased

from app.api.deps import CurrentUser, SessionDep, require_permission
from app.core.config import REPO_ROOT
from app.core.errors import ForbiddenError, NotFoundError, ValidationFailedError
from app.core.security import Permission, Role, has_permission
from app.models import (
    AuditLog,
    Company,
    CreditNote,
    Customer,
    Escalation,
    Invoice,
    Lead,
    Opportunity,
    Order,
    Product,
    Quote,
    RefundRequest,
    SupportTicket,
    WorkflowRun,
)
from app.schemas.views import (
    AuditRow,
    CreditNoteRow,
    EscalationRow,
    InvoiceRow,
    LeadRow,
    OpportunityRow,
    OrderRow,
    Page,
    QuoteRow,
    RefundRow,
    ReportDetail,
    ReportSummary,
    RunSummary,
    ScenarioRunRow,
    TicketRow,
)
from app.services.finance.payments import invoice_outstanding

router = APIRouter(tags=["reads"])
REPORT_DIR = REPO_ROOT / "benchmark" / "reports"
Limit = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[str | None, Query(max_length=80)]


def _reader(permission: Permission) -> Any:
    return Depends(require_permission(permission))


def _int_cursor(cursor: str | None) -> int | None:
    if cursor is None:
        return None
    if not cursor.isdigit():
        raise ValidationFailedError("cursor must be the next_cursor of a previous page")
    return int(cursor)


def _page[R](session: Any, query: Select[Any], key: Any, cursor: str | None, limit: int,
             row: Any) -> Page[R]:
    """Newest first by integer ``key``; ``row`` turns one result row into a read model."""
    before = _int_cursor(cursor)
    if before is not None:
        query = query.where(key < before)
    rows = session.execute(query.order_by(key.desc()).limit(limit + 1)).all()
    items = [row(r) for r in rows[:limit]]
    more = len(rows) > limit
    return Page[R](items=items, next_cursor=str(rows[limit - 1][0].id) if more else None)


# --- workflow runs ------------------------------------------------------------------------------

@router.get("/workflow-runs", response_model=Page[RunSummary])
def list_runs(session: SessionDep, user: CurrentUser, limit: Limit = 50, cursor: Cursor = None,
              status: str | None = None, system_config: str | None = None) -> Page[RunSummary]:
    """Auditors and admins see every run; everyone else sees their own (as ``GET /{id}``)."""
    query = select(WorkflowRun)
    if not (has_permission(user.role, Permission.AUDIT_READ) or user.role == Role.ADMIN):
        query = query.where(WorkflowRun.actor_user_id == user.id)
    if status:
        query = query.where(WorkflowRun.status == status)
    if system_config:
        query = query.where(WorkflowRun.system_config == system_config)
    if cursor:
        try:
            at, run_id = cursor.split("|")
            started, rid = dt.datetime.fromisoformat(at), uuid.UUID(run_id)
        except ValueError as exc:
            raise ValidationFailedError("cursor must be the next_cursor of a previous page") \
                from exc
        query = query.where(or_(WorkflowRun.started_at < started,
                                and_(WorkflowRun.started_at == started, WorkflowRun.id < rid)))
    runs = session.scalars(query.order_by(WorkflowRun.started_at.desc(), WorkflowRun.id.desc())
                           .limit(limit + 1)).all()
    last = runs[limit - 1] if len(runs) > limit else None
    return Page[RunSummary](items=[RunSummary.model_validate(r) for r in runs[:limit]],
                            next_cursor=f"{last.started_at.isoformat()}|{last.id}"
                            if last else None)


# --- sales --------------------------------------------------------------------------------------

@router.get("/sales/leads", response_model=Page[LeadRow],
            dependencies=[_reader(Permission.SALES_READ)])
def list_leads(session: SessionDep, limit: Limit = 50, cursor: Cursor = None) -> Page[LeadRow]:
    q = select(Lead, Company.name, Product.sku).join(Company, Lead.company_id == Company.id) \
        .outerjoin(Product, Lead.product_id == Product.id)
    return _page(session, q, Lead.id, cursor, limit, lambda r: LeadRow.model_validate(
        {**_cols(r[0]), "company": r[1], "product_sku": r[2]}))


@router.get("/sales/opportunities", response_model=Page[OpportunityRow],
            dependencies=[_reader(Permission.SALES_READ)])
def list_opportunities(session: SessionDep, limit: Limit = 50,
                       cursor: Cursor = None) -> Page[OpportunityRow]:
    q = select(Opportunity, Company.name).join(Company, Opportunity.company_id == Company.id)
    return _page(session, q, Opportunity.id, cursor, limit, lambda r: OpportunityRow.model_validate(
        {**_cols(r[0]), "company": r[1]}))


@router.get("/sales/quotes", response_model=Page[QuoteRow],
            dependencies=[_reader(Permission.SALES_READ)])
def list_quotes(session: SessionDep, limit: Limit = 50, cursor: Cursor = None) -> Page[QuoteRow]:
    q = select(Quote, Company.name).join(Opportunity, Quote.opportunity_id == Opportunity.id) \
        .join(Company, Opportunity.company_id == Company.id)
    return _page(session, q, Quote.id, cursor, limit, lambda r: QuoteRow.model_validate(
        {**_cols(r[0]), "company": r[1]}))


# --- orders and support -------------------------------------------------------------------------

@router.get("/orders", response_model=Page[OrderRow],
            dependencies=[_reader(Permission.ORDERS_READ)])
def list_orders(session: SessionDep, limit: Limit = 50, cursor: Cursor = None) -> Page[OrderRow]:
    q = select(Order, Customer.customer_number, Company.name) \
        .join(Customer, Order.customer_id == Customer.id) \
        .join(Company, Customer.company_id == Company.id)
    return _page(session, q, Order.id, cursor, limit, lambda r: OrderRow.model_validate(
        {**_cols(r[0]), "customer_number": r[1], "company": r[2]}))


@router.get("/support/tickets", response_model=Page[TicketRow],
            dependencies=[_reader(Permission.SUPPORT_READ)])
def list_tickets(session: SessionDep, limit: Limit = 50,
                 cursor: Cursor = None) -> Page[TicketRow]:
    q = select(SupportTicket, Customer.customer_number, Order.order_number) \
        .outerjoin(Customer, SupportTicket.customer_id == Customer.id) \
        .outerjoin(Order, SupportTicket.order_id == Order.id)
    return _page(session, q, SupportTicket.id, cursor, limit, lambda r: TicketRow.model_validate(
        {**_cols(r[0]), "customer_number": r[1], "order_number": r[2]}))


# --- finance ------------------------------------------------------------------------------------

@router.get("/finance/invoices", response_model=Page[InvoiceRow],
            dependencies=[_reader(Permission.FINANCE_READ)])
def list_invoices(session: SessionDep, limit: Limit = 50,
                  cursor: Cursor = None) -> Page[InvoiceRow]:
    q = select(Invoice, Order.order_number, Customer.customer_number, Company.name) \
        .join(Order, Invoice.order_id == Order.id) \
        .join(Customer, Invoice.customer_id == Customer.id) \
        .join(Company, Customer.company_id == Company.id)
    return _page(session, q, Invoice.id, cursor, limit, lambda r: InvoiceRow.model_validate(
        {**_cols(r[0]), "order_number": r[1], "customer_number": r[2], "company": r[3],
         "outstanding": invoice_outstanding(r[0])}))


@router.get("/finance/refunds", response_model=Page[RefundRow],
            dependencies=[_reader(Permission.FINANCE_READ)])
def list_refunds(session: SessionDep, limit: Limit = 50,
                 cursor: Cursor = None) -> Page[RefundRow]:
    q = select(RefundRequest, Invoice.invoice_number, SupportTicket.ticket_number) \
        .join(Invoice, RefundRequest.invoice_id == Invoice.id) \
        .outerjoin(SupportTicket, RefundRequest.ticket_id == SupportTicket.id)
    return _page(session, q, RefundRequest.id, cursor, limit, lambda r: RefundRow.model_validate(
        {**_cols(r[0]), "invoice_number": r[1], "ticket_number": r[2]}))


@router.get("/finance/credit-notes", response_model=Page[CreditNoteRow],
            dependencies=[_reader(Permission.FINANCE_READ)])
def list_credit_notes(session: SessionDep, limit: Limit = 50,
                      cursor: Cursor = None) -> Page[CreditNoteRow]:
    paired = aliased(RefundRequest)
    q = select(CreditNote, Invoice.invoice_number, paired.refund_number) \
        .join(Invoice, CreditNote.invoice_id == Invoice.id) \
        .outerjoin(paired, CreditNote.refund_request_id == paired.id)
    return _page(session, q, CreditNote.id, cursor, limit, lambda r: CreditNoteRow.model_validate(
        {**_cols(r[0]), "invoice_number": r[1], "refund_number": r[2]}))


# --- escalations and audit ----------------------------------------------------------------------

@router.get("/escalations", response_model=Page[EscalationRow])
def list_escalations(session: SessionDep, user: CurrentUser, limit: Limit = 50,
                     cursor: Cursor = None, status: str | None = None) -> Page[EscalationRow]:
    """Every role may create escalations; reading the queue needs a domain read permission."""
    if not any(has_permission(user.role, p) for p in (
            Permission.SUPPORT_READ, Permission.FINANCE_READ, Permission.SALES_READ)):
        raise ForbiddenError("reading escalations needs a domain read permission")
    q = select(Escalation)
    if status:
        q = q.where(Escalation.status == status)
    return _page(session, q, Escalation.id, cursor, limit,
                 lambda r: EscalationRow.model_validate(r[0]))


@router.get("/audit-logs", response_model=Page[AuditRow],
            dependencies=[_reader(Permission.AUDIT_READ)])
def list_audit(session: SessionDep, limit: Limit = 50, cursor: Cursor = None,
               entity_type: str | None = None, entity_id: str | None = None,
               run_id: uuid.UUID | None = None) -> Page[AuditRow]:
    q = select(AuditLog)
    if entity_type:
        q = q.where(AuditLog.entity_type == entity_type)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    if run_id:
        q = q.where(AuditLog.run_id == run_id)
    return _page(session, q, AuditLog.id, cursor, limit, lambda r: AuditRow.model_validate(r[0]))


def _cols(entity: Any) -> dict[str, Any]:
    return {c.key: getattr(entity, c.key) for c in entity.__table__.columns}


# --- benchmark reports (read-only; runs are started from the CLI) -------------------------------

def _summary(path: Path, report: dict[str, Any]) -> ReportSummary:
    if "pairs" in report:                                    # flowops-bench compare output
        return ReportSummary(id=path.stem, kind="comparison", config=None, split=report["split"],
                             model=None, k=None, git_sha=None, started_at=None,
                             partially_consumed=any(c["partially_consumed"]
                                                    for c in report["configs"]),
                             tsr=None, pvr=None, uca=None)
    meta, metrics = report["meta"], report["metrics"]
    return ReportSummary(id=path.stem, kind="run", config=meta["config"], split=meta["split"],
                         model=meta.get("model"), k=meta.get("k"), git_sha=meta.get("git_sha"),
                         started_at=meta.get("started_at"),
                         partially_consumed=bool(meta.get("heldout_declarations"))
                         and meta["split"] == "heldout",
                         tsr=metrics.get("tsr"), pvr=metrics.get("pvr"), uca=metrics.get("uca"))


def _reports() -> list[tuple[Path, dict[str, Any]]]:
    out = []
    for path in sorted(REPORT_DIR.glob("*.json"), reverse=True):
        report = json.loads(path.read_text(encoding="utf-8"))
        if "pairs" in report or ("meta" in report and "metrics" in report):
            out.append((path, report))
    return out


@router.get("/benchmark/reports", response_model=list[ReportSummary])
def list_reports(_user: CurrentUser) -> list[ReportSummary]:
    return [_summary(p, r) for p, r in _reports()]


@router.get("/benchmark/reports/{report_id}", response_model=ReportDetail)
def get_report(report_id: str, _user: CurrentUser) -> ReportDetail:
    found = next(((p, r) for p, r in _reports() if p.stem == report_id), None)
    if found is None:                    # also covers ids like "../x": only listed files match
        raise NotFoundError("benchmark report not found")
    path, report = found
    summary = _summary(path, report)
    if summary.kind == "comparison":
        return ReportDetail(**summary.model_dump(), metrics={}, runs=[], comparison=report)
    runs = [ScenarioRunRow(scenario_id=r["scenario_id"], attempt=r["attempt"],
                           success=r["grade"]["success"],
                           decision_expected=r["grade"].get("decision_expected"),
                           decision_derived=r["grade"].get("decision_derived"),
                           error_tag=r["grade"].get("error_tag"), latency_s=r["latency_s"])
            for r in report["runs"]]
    return ReportDetail(**summary.model_dump(), metrics=report["metrics"], runs=runs,
                        comparison=None)
