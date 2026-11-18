"""Config A driver: one deterministic run, from request text to a terminal state or an approval
pause (docs/architecture/03-state-machines.md §1, §2; ADR-0008 synchronous runs).

    validate_input -> understand (rule parser) -> playbook (resolve_context, plan, execute)
                   -> finalize

A run that pauses for approval is resumed by :meth:`ConfigA.resume`, called after the human
decision. The resume carries no authority: the executor re-reads the approval row and re-runs
every guard.
"""

import dataclasses
import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.text import normalize_company_name
from app.models import (
    ApprovalRequest,
    Company,
    Lead,
    Opportunity,
    Product,
    User,
    WorkflowRun,
)
from app.models.enums import (
    OpportunityStage,
    RunChannel,
    RunStatus,
    SystemConfig,
    WorkflowType,
)
from app.policies.engine import load_active_policies
from app.tools.executor import ToolExecutor
from app.workflows.config_a import playbooks as pb
from app.workflows.config_a.parser import Intent, Parsed, parse
from app.workflows.runs import MAX_REQUEST_CHARS, RunRecorder

CLOSED_WITHOUT_DECISION = ("expired", "cancelled")


class ConfigA:
    def __init__(self, executor: ToolExecutor, *, clock: Clock) -> None:
        self.executor = executor
        self.clock = clock

    def submit(self, session: Session, *, actor: User, text: str,
               channel: RunChannel = RunChannel.API, idempotency_key: str | None = None
               ) -> WorkflowRun:
        rec = RunRecorder.create(session, actor=actor, text=text,
                                 config=SystemConfig.DETERMINISTIC, channel=channel,
                                 clock=self.clock, idempotency_key=idempotency_key)
        with rec.step("validate_input", chars=len(text)) as st:
            problem = None
            if not text.strip():
                problem = "empty request"
            elif len(text) > MAX_REQUEST_CHARS:
                problem = f"request longer than {MAX_REQUEST_CHARS} characters"
            elif not actor.is_active:
                problem = "inactive user"
            st.output = {"ok": problem is None, "problem": problem}
        if problem is not None:
            return rec.finish(RunStatus.REJECTED, outcome={"decision": "deny", "summary": problem},
                              error_code="INVALID_INPUT", detail=problem)
        rec.move(RunStatus.RUNNING)

        with rec.step("understand", method="rule_parser") as st:
            parsed = parse(text)
            st.output = {"intent": parsed.intent, "orders": list(parsed.order_numbers),
                         "invoices": list(parsed.invoice_numbers),
                         "quotes": list(parsed.quote_numbers),
                         "payments": list(parsed.payment_references),
                         "products": list(parsed.product_skus), "quantity": parsed.quantity,
                         "category": parsed.category, "preference": parsed.preference,
                         "rejected_remedies": list(parsed.rejected_remedies),
                         "company_name": parsed.company_name}
        if parsed.intent == Intent.UNKNOWN:
            return rec.finish(RunStatus.NEEDS_CLARIFICATION, intent=parsed.intent, outcome={
                "decision": "clarify",
                "summary": "The request was not understood. Please name the order, invoice, "
                           "quote or payment and what should happen."})

        parsed = enrich(session, parsed, text)
        if parsed.intent == Intent.NEW_LEAD and "follow_up" in parsed.notes \
                and existing_lead(session, parsed):
            outcome = pb.Outcome(RunStatus.COMPLETED, "flag_duplicate_lead",
                                 "A follow-up about a lead that already exists; nothing new was "
                                 "created.", WorkflowType.SALES)
            return self._finalize(rec, outcome, parsed.intent)

        act = pb.Actions(self.executor, session, actor, rec.run.id, load_active_policies(session))
        if parsed.intent in (Intent.DELIVERY_ISSUE, Intent.REFUND_REQUEST):
            outcome = pb.delivery_issue(rec, act, parsed, text)
        else:
            outcome = pb.dispatch(rec, act, parsed, text)
        return self._finalize(rec, outcome, parsed.intent)

    def resume(self, session: Session, *, run_id: uuid.UUID) -> WorkflowRun:
        rec = RunRecorder.load(session, run_id, self.clock)
        run = rec.run
        if run.status != RunStatus.AWAITING_APPROVAL or not run.outcome \
                or "resume" not in run.outcome:
            return run
        approval = session.scalar(select(ApprovalRequest)
                                  .where(ApprovalRequest.requested_by_run_id == run.id)
                                  .order_by(ApprovalRequest.created_at.desc()).limit(1))
        status = approval.status if approval is not None else "missing"
        if status == "pending":
            return run                                   # nothing decided yet
        actor = session.get_one(User, run.actor_user_id)
        state = dict(run.outcome["resume"])
        intent = run.intent or ""
        workflow_type = run.workflow_type or WorkflowType.SUPPORT
        if status not in CLOSED_WITHOUT_DECISION:
            # Expired / cancelled: the cleanup below runs while the run is still
            # awaiting_approval, which may only move to cancelled (03 Figure 3.1).
            rec.move(RunStatus.RUNNING)
        with rec.step("await_approval", approval_request_id=str(approval.id) if approval else None
                      ) as st:
            st.output = {"approval_status": status}
        act = pb.Actions(self.executor, session, actor, run.id, load_active_policies(session))
        with rec.step("execute", resumed_stage=state["stage"]) as st:
            outcome = pb.resume_after_approval(act, state, status, workflow_type)
            st.output = {"status": outcome.status, "decision": outcome.decision}
        return self._finalize(rec, outcome, intent)

    def _finalize(self, rec: RunRecorder, outcome: pb.Outcome, intent: str) -> WorkflowRun:
        with rec.step("finalize", status=outcome.status) as st:
            st.output = {"decision": outcome.decision, "summary": outcome.summary}
        return rec.finish(outcome.status, outcome=outcome.as_dict(),
                          workflow_type=outcome.workflow_type, intent=str(intent),
                          error_code=outcome.error_code)


# --- Config A-only context enrichment (rules over the database; Config C does not use these) ---

def known_company(session: Session, text: str) -> Company | None:
    """The one company named in the text: its full name, or else its first name word alone
    ("Orion", "Bharat Retail's") when no other company shares that word."""
    exact = pb.find_companies_named(session, text)
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    words = set(normalize_company_name(re.sub(r"[^A-Za-z0-9& ]+", " ", text)).split())
    companies = list(session.scalars(select(Company)))
    firsts = [c.normalized_name.split()[0] for c in companies]
    hits = [c for c, first in zip(companies, firsts, strict=True)
            if first in words and firsts.count(first) == 1]
    return hits[0] if len(hits) == 1 else None


def _open_opportunity_skus(session: Session, company: Company) -> list[str]:
    return list(session.scalars(
        select(Product.sku).join(Lead, Lead.product_id == Product.id)
        .join(Opportunity, Opportunity.lead_id == Lead.id)
        .where(Opportunity.company_id == company.id,
               Opportunity.stage.in_((OpportunityStage.PROSPECTING, OpportunityStage.QUOTED)))))


def enrich(session: Session, p: Parsed, text: str) -> Parsed:
    """Fill what the text leaves implicit from the database: the company of a lead or quote, and
    the product of a quote on a company's only open opportunity ("those 20 seats")."""
    if p.intent not in (Intent.NEW_LEAD, Intent.QUOTE):
        return p
    company = known_company(session, text)
    if company is None:
        return p
    changes: dict[str, object] = {}
    if p.intent == Intent.QUOTE or not p.company_name:
        changes["company_name"] = company.name
    if p.intent == Intent.QUOTE and not p.product_skus:
        skus = _open_opportunity_skus(session, company)
        if len(skus) == 1:
            changes["product_skus"] = (skus[0],)
    return dataclasses.replace(p, **changes) if changes else p  # type: ignore[arg-type]


def existing_lead(session: Session, p: Parsed) -> bool:
    """Does a lead (any status) already exist for this company and product?"""
    if not p.company_name or len(p.product_skus) != 1:
        return False
    key = normalize_company_name(p.company_name)
    return session.scalar(
        select(Lead.id).join(Company, Company.id == Lead.company_id)
        .join(Product, Product.id == Lead.product_id)
        .where(Company.normalized_name == key, Product.sku == p.product_skus[0]).limit(1)
    ) is not None

