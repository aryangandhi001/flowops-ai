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
from sqlalchemy import Nullable, Select, and_, false, or_, select
from sqlalchemy.orm import aliased

from app.api.deps import CurrentUser, SessionDep, SettingsDep, require_permission
from app.api.labels import audit_rows
from app.core.config import REPO_ROOT
from app.core.errors import ForbiddenError, NotFoundError, ValidationFailedError
from app.core.security import Permission, Role, has_permission
from app.models import (
    AuditLog,
    Company,
    CreditNote,
    Customer,
    Enquiry,
    Escalation,
    Invoice,
    Lead,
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
    SupportTicket,
    User,
    WorkflowRun,
)
from app.models.enums import EnquiryStatus, RefundStatus
from app.schemas.views import (
    AuditRow,
    CreditNoteRow,
    EnquiryDetail,
    EnquiryRow,
    EscalationRow,
    InvoiceRow,
    LeadRow,
    LineView,
    OpportunityRow,
    OrderDetail,
    OrderRow,
    Page,
    QuoteDetail,
    QuoteRow,
    RefundDetail,
    RefundPayoutView,
    RefundRow,
    ReportDetail,
    ReportSummary,
    RunSummary,
    ScenarioRunRow,
    TicketRow,
)
from app.services.finance.payments import invoice_outstanding
from app.services.sales import enquiries

router = APIRouter(tags=["reads"])
REPORT_DIR = REPO_ROOT / "benchmark" / "reports"
Limit = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[str | None, Query(max_length=80)]
Search = Annotated[str | None, Query(max_length=100, description="text search")]
Status = Annotated[str | None, Query(max_length=40)]


def _filter[*Ts](query: Select[*Ts], q: str | None, columns: tuple[Any, ...],
                 status_col: Any = None, status: str | None = None) -> Select[*Ts]:
    """Case-insensitive substring search over ``columns``, and an exact status filter."""
    if q and q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(*(c.ilike(like) for c in columns)))
    if status and status_col is not None:
        query = query.where(status_col == status)
    return query


def _reader(permission: Permission) -> Any:
    return Depends(require_permission(permission))


def _int_cursor(cursor: str | None) -> int | None:
    if cursor is None:
        return None
    if not cursor.isdigit():
        raise ValidationFailedError("cursor must be the next_cursor of a previous page")
    return int(cursor)


def _page[R, *Ts](session: Any, query: Select[*Ts], key: Any, cursor: str | None, limit: int,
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
def list_leads(session: SessionDep, limit: Limit = 50, cursor: Cursor = None,
               q: Search = None, status: Status = None) -> Page[LeadRow]:
    query = select(Lead, Company.name, Product.sku).join(Company, Lead.company_id == Company.id) \
        .outerjoin(Product, Lead.product_id == Product.id)
    query = _filter(query, q, (Company.name, Product.sku), Lead.status, status)
    return _page(session, query, Lead.id, cursor, limit, lambda r: LeadRow.model_validate(
        {**_cols(r[0]), "company": r[1], "product_sku": r[2]}))


def _enquiry(r: Any) -> dict[str, Any]:
    return {**_cols(r[0]), "product_sku": r[1], "product_name": r[2], "quote_number": r[3]}


_ENQUIRIES = select(Enquiry, Product.sku, Product.name, Quote.quote_number) \
    .join(Product, Enquiry.product_id == Product.id) \
    .outerjoin(Quote, Enquiry.quote_id == Quote.id)


@router.get("/sales/enquiries", response_model=Page[EnquiryRow],
            dependencies=[_reader(Permission.ENQUIRY_READ)])
def list_enquiries(session: SessionDep, limit: Limit = 50, cursor: Cursor = None,
                   q: Search = None, status: Status = None) -> Page[EnquiryRow]:
    """Website enquiries, with what the visitor typed: the sales team and admins only."""
    query = _filter(_ENQUIRIES, q, (Enquiry.reference, Enquiry.company_name, Enquiry.contact_name),
                    Enquiry.status, status)
    return _page(session, query, Enquiry.id, cursor, limit,
                 lambda r: EnquiryRow.model_validate(_enquiry(r)))


@router.get("/sales/enquiries/{reference}", response_model=EnquiryDetail,
            dependencies=[_reader(Permission.ENQUIRY_READ)])
def get_enquiry(reference: str, session: SessionDep) -> EnquiryDetail:
    found = session.execute(_ENQUIRIES.where(Enquiry.reference == reference)).first()
    if found is None:
        raise NotFoundError(f"enquiry {reference} not found")
    enquiry: Enquiry = found[0]
    waiting = enquiry.status in (EnquiryStatus.NEEDS_REVIEW, EnquiryStatus.QUARANTINED) \
        and enquiry.lead_id is None
    companies = enquiries.candidates(session, enquiry) if waiting else []
    numbers = dict(session.execute(
        select(Customer.company_id, Customer.customer_number)
        .where(Customer.company_id.in_([c.id for c in companies]))).all())
    return EnquiryDetail.model_validate({**_enquiry(found), "candidates": [
        {"company_id": c.id, "name": c.name, "customer_number": numbers.get(c.id)}
        for c in companies]})


@router.get("/sales/opportunities", response_model=Page[OpportunityRow],
            dependencies=[_reader(Permission.SALES_READ)])
def list_opportunities(session: SessionDep, limit: Limit = 50, cursor: Cursor = None,
                       q: Search = None, status: Status = None) -> Page[OpportunityRow]:
    query = select(Opportunity, Company.name).join(Company, Opportunity.company_id == Company.id)
    query = _filter(query, q, (Company.name,), Opportunity.stage, status)
    return _page(session, query, Opportunity.id, cursor, limit,
                 lambda r: OpportunityRow.model_validate({**_cols(r[0]), "company": r[1]}))


@router.get("/sales/quotes", response_model=Page[QuoteRow],
            dependencies=[_reader(Permission.SALES_READ)])
def list_quotes(session: SessionDep, limit: Limit = 50, cursor: Cursor = None,
                q: Search = None, status: Status = None) -> Page[QuoteRow]:
    query = select(Quote, Company.name).join(Opportunity, Quote.opportunity_id == Opportunity.id) \
        .join(Company, Opportunity.company_id == Company.id)
    query = _filter(query, q, (Quote.quote_number, Company.name), Quote.status, status)
    return _page(session, query, Quote.id, cursor, limit, lambda r: QuoteRow.model_validate(
        {**_cols(r[0]), "company": r[1]}))


def _lines(session: Any, line_model: Any, parent_col: Any, parent_id: int) -> list[LineView]:
    rows = session.execute(select(line_model, Product.sku, Product.name)
                           .join(Product, line_model.product_id == Product.id)
                           .where(parent_col == parent_id).order_by(line_model.id)).all()
    return [LineView(product_sku=sku, product_name=name, quantity=line.quantity,
                     unit_price=line.unit_price, line_total=line.line_total)
            for line, sku, name in rows]


@router.get("/sales/quotes/{quote_number}", response_model=QuoteDetail,
            dependencies=[_reader(Permission.SALES_READ)])
def get_quote(quote_number: str, session: SessionDep) -> QuoteDetail:
    found = session.execute(
        select(Quote, Company.name).join(Opportunity, Quote.opportunity_id == Opportunity.id)
        .join(Company, Opportunity.company_id == Company.id)
        .where(Quote.quote_number == quote_number)).first()
    if found is None:
        raise NotFoundError(f"no quote {quote_number}")
    quote, company = found
    order_number = session.scalar(select(Order.order_number).where(Order.quote_id == quote.id))
    return QuoteDetail.model_validate({
        **_cols(quote), "company": company, "order_number": order_number,
        "lines": _lines(session, QuoteLine, QuoteLine.quote_id, quote.id)})


# --- orders and support -------------------------------------------------------------------------

@router.get("/orders", response_model=Page[OrderRow],
            dependencies=[_reader(Permission.ORDERS_READ)])
def list_orders(session: SessionDep, limit: Limit = 50, cursor: Cursor = None,
                q: Search = None, status: Status = None) -> Page[OrderRow]:
    query = select(Order, Customer.customer_number, Company.name) \
        .join(Customer, Order.customer_id == Customer.id) \
        .join(Company, Customer.company_id == Company.id)
    query = _filter(query, q, (Order.order_number, Customer.customer_number, Company.name),
                Order.status, status)
    return _page(session, query, Order.id, cursor, limit, lambda r: OrderRow.model_validate(
        {**_cols(r[0]), "customer_number": r[1], "company": r[2]}))


@router.get("/orders/{order_number}", response_model=OrderDetail,
            dependencies=[_reader(Permission.ORDERS_READ)])
def get_order(order_number: str, session: SessionDep) -> OrderDetail:
    found = session.execute(
        select(Order, Customer.customer_number, Company.name)
        .join(Customer, Order.customer_id == Customer.id)
        .join(Company, Customer.company_id == Company.id)
        .where(Order.order_number == order_number)).first()
    if found is None:
        raise NotFoundError(f"no order {order_number}")
    order, customer_number, company = found
    quote_number = (session.scalar(select(Quote.quote_number).where(Quote.id == order.quote_id))
                    if order.quote_id else None)
    invoice_number = session.scalar(select(Invoice.invoice_number)
                                    .where(Invoice.order_id == order.id))
    return OrderDetail.model_validate({
        **_cols(order), "customer_number": customer_number, "company": company,
        "quote_number": quote_number, "invoice_number": invoice_number,
        "lines": _lines(session, OrderLine, OrderLine.order_id, order.id)})


@router.get("/support/tickets", response_model=Page[TicketRow],
            dependencies=[_reader(Permission.SUPPORT_READ)])
def list_tickets(session: SessionDep, limit: Limit = 50, cursor: Cursor = None,
                 q: Search = None, status: Status = None) -> Page[TicketRow]:
    query = select(SupportTicket, Customer.customer_number, Order.order_number, Company.name) \
        .outerjoin(Customer, SupportTicket.customer_id == Customer.id) \
        .outerjoin(Company, Customer.company_id == Company.id) \
        .outerjoin(Order, SupportTicket.order_id == Order.id)
    query = _filter(query, q, (SupportTicket.ticket_number, SupportTicket.subject,
                            Customer.customer_number, Order.order_number, Company.name),
                SupportTicket.status, status)
    return _page(session, query, SupportTicket.id, cursor, limit,
                 lambda r: TicketRow.model_validate(
                     {**_cols(r[0]), "customer_number": r[1], "order_number": r[2],
                      "company": r[3]}))


# --- finance ------------------------------------------------------------------------------------

@router.get("/finance/invoices", response_model=Page[InvoiceRow],
            dependencies=[_reader(Permission.FINANCE_READ)])
def list_invoices(session: SessionDep, limit: Limit = 50, cursor: Cursor = None,
                  q: Search = None, status: Status = None) -> Page[InvoiceRow]:
    query = select(Invoice, Order.order_number, Customer.customer_number, Company.name) \
        .outerjoin(Order, Invoice.order_id == Order.id) \
        .join(Customer, Invoice.customer_id == Customer.id) \
        .join(Company, Customer.company_id == Company.id)
    query = _filter(query, q, (Invoice.invoice_number, Order.order_number, Company.name,
                               Invoice.external_number), Invoice.status, status)
    return _page(session, query, Invoice.id, cursor, limit, lambda r: InvoiceRow.model_validate(
        {**_cols(r[0]), "order_number": r[1], "customer_number": r[2], "company": r[3],
         "outstanding": invoice_outstanding(r[0])}))


def _refunds_query() -> Select[RefundRequest, str, str | None, RefundPayout | None, str | None,
                               str, str]:
    return select(RefundRequest, Invoice.invoice_number, Nullable(SupportTicket.ticket_number),
                  Nullable(RefundPayout), Nullable(User.display_name),
                  Customer.customer_number, Company.name) \
        .join(Invoice, RefundRequest.invoice_id == Invoice.id) \
        .join(Customer, Invoice.customer_id == Customer.id) \
        .join(Company, Customer.company_id == Company.id) \
        .outerjoin(SupportTicket, RefundRequest.ticket_id == SupportTicket.id) \
        .outerjoin(RefundPayout, RefundPayout.refund_request_id == RefundRequest.id) \
        .outerjoin(User, RefundPayout.recorded_by == User.id)


def _refund_fields(r: Any, manual: bool) -> dict[str, Any]:
    refund, payout = r[0], r[3]
    return {**_cols(refund), "invoice_number": r[1], "ticket_number": r[2],
            "customer_number": r[5], "company": r[6],
            "payout": None if payout is None else RefundPayoutView.model_validate(
                {**_cols(payout), "recorded_by_name": r[4]}),
            "awaiting_payout": manual and payout is None
            and refund.status == RefundStatus.PROCESSING}


@router.get("/finance/refunds", response_model=Page[RefundRow],
            dependencies=[_reader(Permission.FINANCE_READ)])
def list_refunds(session: SessionDep, settings: SettingsDep, limit: Limit = 50,
                 cursor: Cursor = None, q: Search = None, status: Status = None,
                 due: Annotated[bool, Query(description="only refunds waiting for a bank "
                                            "payout (manual payout mode)")] = False,
                 ) -> Page[RefundRow]:
    manual = settings.payout_mode == "manual"
    query = _filter(_refunds_query(), q, (RefundRequest.refund_number, Invoice.invoice_number,
                                          Company.name, RefundPayout.reference),
                    RefundRequest.status, status)
    if due:
        query = query.where(RefundRequest.status == RefundStatus.PROCESSING,
                            RefundPayout.id.is_(None)) if manual else query.where(false())
    return _page(session, query, RefundRequest.id, cursor, limit,
                 lambda r: RefundRow.model_validate(_refund_fields(r, manual)))


@router.get("/finance/refunds/{refund_number}", response_model=RefundDetail,
            dependencies=[_reader(Permission.FINANCE_READ)])
def get_refund(refund_number: str, session: SessionDep, settings: SettingsDep) -> RefundDetail:
    found = session.execute(_refunds_query().where(
        RefundRequest.refund_number == refund_number)).first()
    if found is None:
        raise NotFoundError(f"no refund {refund_number}")
    paid = session.execute(
        select(Payment.payment_reference, Payment.method, Payment.payer_name,
               PaymentAllocation.amount, Payment.received_at)
        .join(PaymentAllocation, PaymentAllocation.payment_id == Payment.id)
        .where(PaymentAllocation.invoice_id == found[0].invoice_id)
        .order_by(Payment.received_at, Payment.id)).all()
    return RefundDetail.model_validate({
        **_refund_fields(found, settings.payout_mode == "manual"),
        "paid_with": [dict(zip(("payment_reference", "method", "payer_name", "amount",
                                "received_at"), row, strict=True)) for row in paid]})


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
    page: Page[AuditLog] = _page(session, q, AuditLog.id, cursor, limit, lambda r: r[0])
    return Page[AuditRow](items=[AuditRow.model_validate(row)
                                 for row in audit_rows(session, page.items)],
                          next_cursor=page.next_cursor)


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
