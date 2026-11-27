"""Config A playbooks: fixed, deterministic decision rules over resolved records.

Each playbook walks the same nodes as the Config C graph (``resolve_context`` → ``plan`` →
``execute`` → ``verify``) so traces of the two configurations can be compared node by node. The
difference is only *who understands and chooses*: here, rules; in Config C, a validated LLM inside
the same bounds.

Every write is a ToolExecutor call made **as the human who submitted the request**. A playbook
never computes permissions or policy itself; when the executor refuses, the playbook turns the
refusal into the right run outcome (rejected, escalated, clarification, awaiting approval).

Decision labels match FlowOps-Bench (docs/architecture/06-benchmark-design.md §4.3).
"""

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.money import money
from app.core.text import normalize_company_name
from app.models import (
    Company,
    Customer,
    Invoice,
    Lead,
    Opportunity,
    Order,
    OrderLine,
    Payment,
    Product,
    RefundRequest,
    ToolExecution,
    User,
)
from app.models.enums import (
    OpportunityStage,
    ResolutionType,
    RunStatus,
    TicketCategory,
    ToolExecutionStatus,
    WorkflowType,
)
from app.policies.engine import PolicySet
from app.services.finance import payments as payment_svc
from app.services.finance.refunds import OPEN_REFUND
from app.services.support.tickets import order_candidates
from app.tools.executor import ToolExecutor, ToolOutcome
from app.workflows.config_a.parser import Intent, Parsed, Remedy
from app.workflows.runs import RunRecorder

S = ToolExecutionStatus


@dataclass
class Outcome:
    status: RunStatus
    decision: str
    summary: str
    workflow_type: WorkflowType
    data: dict[str, Any] = field(default_factory=dict)
    resume: dict[str, Any] | None = None
    error_code: str | None = None

    def as_dict(self) -> dict[str, Any]:
        body = {"decision": self.decision, "summary": self.summary, **self.data}
        if self.resume is not None:
            body["resume"] = self.resume
        return body


class Actions:
    """Executor calls for one run, with stable plan-step names (operation idempotency keys)."""

    def __init__(self, executor: ToolExecutor, session: Session, actor: User,
                 run_id: uuid.UUID, policies: PolicySet) -> None:
        self.executor, self.session, self.actor = executor, session, actor
        self.run_id, self.policies = run_id, policies
        self.calls: list[ToolOutcome] = []

    def __call__(self, step: str, tool: str, **args: Any) -> ToolOutcome:
        out = self.executor.execute(self.session, tool=tool, args=args, actor=self.actor,
                                    run_id=self.run_id, policies=self.policies, plan_step=step)
        self.calls.append(out)
        return out

    def escalate(self, entity_type: str, entity_id: str, reason: str, role: str,
                 summary: str) -> ToolOutcome:
        return self(f"escalate.{reason}", "escalate_case", entity_type=entity_type,
                    entity_id=entity_id, reason_code=reason, assigned_role=role,
                    summary=summary[:500])


def _refused(out: ToolOutcome, actions: Actions, wt: WorkflowType, entity: tuple[str, str],
             role: str) -> Outcome:
    """Turn a non-successful tool outcome into the run's terminal outcome."""
    data = {"tool": out.tool_name, "tool_status": out.status, "detail": out.detail}
    if out.status in (S.POLICY_DENIED, S.UNAUTHORIZED):
        return Outcome(RunStatus.REJECTED, "deny", out.detail or "not allowed", wt, data,
                       error_code=out.error_code)
    if out.status == S.FAILED and out.error_code in ("POSSIBLE_DUPLICATE", "AMBIGUOUS"):
        actions.escalate(*entity, "possible_duplicate", role, out.detail or "")
        return Outcome(RunStatus.ESCALATED, "escalate", out.detail or "", wt, data,
                       error_code=out.error_code)
    reason = "verification_failed" if out.status == S.VERIFICATION_FAILED else "tool_failure"
    actions.escalate(*entity, reason, role, f"{out.tool_name}: {out.detail}")
    return Outcome(RunStatus.FAILED, "escalate", f"{out.tool_name} failed: {out.detail}", wt,
                   data, error_code=out.error_code)


_STATE_REFUSALS = ("INVALID_STATE_TRANSITION", "VALIDATION_ERROR")


def _clarify(question: str, wt: WorkflowType, **data: Any) -> Outcome:
    return Outcome(RunStatus.NEEDS_CLARIFICATION, "clarify", question, wt, data)


# --- context resolution (deterministic reads) ---------------------------------------------

def find_customers_named(session: Session, text: str) -> list[Customer]:
    """Customers whose normalized company name appears as whole words in the text."""
    haystack = f" {normalize_company_name(re.sub(r'[^A-Za-z0-9& ]+', ' ', text))} "
    rows = session.execute(select(Customer, Company).join(Company)).all()
    return [c for c, company in rows if f" {company.normalized_name} " in haystack]


def resolve_customer(session: Session, p: Parsed, text: str) -> tuple[Customer | None, str]:
    if p.customer_numbers:
        c = session.scalar(select(Customer).where(Customer.customer_number
                                                  == p.customer_numbers[0]))
        return c, "customer number"
    for number in p.order_numbers:
        order = session.scalar(select(Order).where(Order.order_number == number))
        if order is not None:
            return session.get(Customer, order.customer_id), "order number"
    for number in p.invoice_numbers:
        inv = session.scalar(select(Invoice).where(Invoice.invoice_number == number))
        if inv is not None:
            return session.get(Customer, inv.customer_id), "invoice number"
    named = find_customers_named(session, text)
    if len(named) == 1:
        return named[0], "company name"
    return None, "ambiguous company name" if named else "no customer reference"


def order_lines(session: Session, order: Order) -> list[tuple[OrderLine, Product]]:
    return [(line, product) for line, product in session.execute(
        select(OrderLine, Product).join(Product).where(OrderLine.order_id == order.id)).all()]


# --- playbooks ----------------------------------------------------------------------------------

def new_lead(rec: RunRecorder, act: Actions, p: Parsed) -> Outcome:
    wt = WorkflowType.SALES
    with rec.step("resolve_context", company=p.company_name, skus=list(p.product_skus)) as st:
        st.output = {"company_name": p.company_name, "product_sku": (p.product_skus or [None])[0],
                     "quantity": p.quantity}
    if not p.company_name:
        return _clarify("Which company is the lead for?", wt)
    if len(p.product_skus) != 1:
        return _clarify("Which single product is the lead interested in?", wt,
                        candidates=list(p.product_skus))
    with rec.step("execute", plan=["create_lead", "qualify_lead", "create_opportunity"]) as st:
        args: dict[str, Any] = {"company_name": p.company_name, "product_sku": p.product_skus[0],
                                "source": "api"}
        if p.quantity:
            args["quantity"] = p.quantity
        if p.contact_email:
            args["contact_email"] = p.contact_email
        if p.budget is not None:
            args["budget_amount"] = str(p.budget)
        lead = act("lead.create", "create_lead", **args)
        st.output = {"create_lead": lead.status, "error_code": lead.error_code}
        if lead.error_code == "DUPLICATE_RECORD":
            return Outcome(RunStatus.COMPLETED, "flag_duplicate_lead",
                           "A lead for this company and product is already open or in "
                           "progress; nothing was created.", wt,
                           {"detail": lead.detail})
        if not lead.succeeded:
            return _refused(lead, act, wt, ("company", p.company_name), "sales_manager")
        assert lead.result is not None
        lead_id = lead.result["lead_id"]
        qualified = act("lead.qualify", "qualify_lead", lead_id=lead_id)
        if not qualified.succeeded:
            return _refused(qualified, act, wt, ("lead", str(lead_id)), "sales_manager")
        assert qualified.result is not None
        st.output["qualification"] = qualified.result
        if qualified.result["status"] != "qualified":
            return Outcome(RunStatus.COMPLETED, "create_lead",
                           f"Lead created but not qualified (score {qualified.result['score']}).",
                           wt, {"lead_id": lead_id, "score": qualified.result["score"]})
        opp = act("lead.convert", "create_opportunity", lead_id=lead_id)
        if not opp.succeeded:
            return _refused(opp, act, wt, ("lead", str(lead_id)), "sales_manager")
        assert opp.result is not None
    return Outcome(RunStatus.COMPLETED, "create_opportunity",
                   f"Lead qualified (score {qualified.result['score']}) and converted.", wt,
                   {"lead_id": lead_id, "opportunity_id": opp.result["opportunity_id"]})


def accept_quote(rec: RunRecorder, act: Actions, p: Parsed) -> Outcome:
    wt = WorkflowType.SALES
    if len(p.quote_numbers) != 1:
        return _clarify("Which quote should be accepted?", wt, candidates=list(p.quote_numbers))
    with rec.step("execute", plan=["accept_quote"]) as st:
        out = act("quote.accept", "accept_quote", quote_number=p.quote_numbers[0])
        st.output = {"status": out.status, "error_code": out.error_code}
    if out.status == S.FAILED and out.error_code in _STATE_REFUSALS:
        # expired, already accepted or otherwise not acceptable: a business "no", not an outage
        return Outcome(RunStatus.REJECTED, "deny", out.detail or "quote cannot be accepted", wt,
                       {"tool": out.tool_name, "detail": out.detail}, error_code=out.error_code)
    if not out.succeeded:
        return _refused(out, act, wt, ("quote", p.quote_numbers[0]), "sales_manager")
    assert out.result is not None
    return Outcome(RunStatus.COMPLETED, "accept_quote",
                   f"Quote accepted; order {out.result['order_number']} created.", wt,
                   {"order_number": out.result["order_number"]})


def match_payment(rec: RunRecorder, act: Actions, p: Parsed) -> Outcome:
    wt = WorkflowType.FINANCE
    s = act.session
    with rec.step("resolve_context", references=list(p.payment_references)) as st:
        payment = s.scalar(select(Payment).where(Payment.payment_reference.in_(
            p.payment_references))) if p.payment_references else None
        decision = payment_svc.auto_match(s, payment, act.policies) \
            if payment is not None and payment.status == "unmatched" else None
        st.output = {"payment": payment.payment_reference if payment else None,
                     "payment_status": payment.status if payment else None,
                     "match": decision.action if decision else None,
                     "reason": decision.reason if decision else None}
    if payment is None:
        return _clarify("Which payment (bank reference) should be matched?", wt)
    if decision is None:
        return Outcome(RunStatus.COMPLETED, "no_action",
                       f"Payment {payment.payment_reference} is already {payment.status}.", wt)
    ref = payment.payment_reference
    with rec.step("execute", plan=[decision.action]) as st:
        if decision.action == "allocate":
            out = act("payment.allocate", "allocate_payment", payment_reference=ref,
                      invoice_number=decision.invoice_number, amount=str(decision.amount))
            st.output = {"allocate_payment": out.status}
            if not out.succeeded:
                return _refused(out, act, wt, ("payment", ref), "finance_analyst")
            return Outcome(RunStatus.COMPLETED, "allocate_payment",
                           f"{ref} allocated to {decision.invoice_number}: {decision.reason}.",
                           wt, {"invoice_number": decision.invoice_number,
                                "amount": str(decision.amount)})
        status, reason = (("flagged_duplicate", "suspected_duplicate_payment")
                          if decision.action == "flag_duplicate"
                          else ("needs_review", "ambiguous_match"))
        flagged = act("payment.flag", "flag_payment", payment_reference=ref, status=status,
                      reason=decision.reason)
        st.output = {"flag_payment": flagged.status}
        if not flagged.succeeded:
            return _refused(flagged, act, wt, ("payment", ref), "finance_analyst")
        act.escalate("payment", ref, reason, "finance_analyst", decision.reason)
    return Outcome(RunStatus.ESCALATED, "flag_payment", f"{ref} held for review: "
                   f"{decision.reason}.", wt, {"duplicate_of": decision.duplicate_of})


@dataclass
class SupportContext:
    """Who and which order a support request is about (reads only)."""

    customer: Customer | None
    resolved_by: str
    candidates: list[Order]


def support_context(s: Session, p: Parsed, text: str) -> SupportContext:
    customer, how = resolve_customer(s, p, text)
    candidates: list[Order] = []
    if customer is not None:
        order_number = p.order_numbers[0] if p.order_numbers else None
        if order_number is None and p.invoice_numbers:
            inv = s.scalar(select(Invoice).where(Invoice.invoice_number == p.invoice_numbers[0]))
            order = s.get(Order, inv.order_id) if inv is not None else None
            order_number = order.order_number if order else None
        sku = p.product_skus[0] if len(p.product_skus) == 1 else None
        candidates = order_candidates(s, customer=customer, order_number=order_number,
                                      product_sku=sku)
    return SupportContext(customer, how, candidates)


@dataclass(frozen=True)
class RemedyPlan:
    """``default`` is Config A's rule; ``eligible`` is what a chooser (Config C) may pick from."""

    default: str
    eligible: tuple[str, ...]
    physical: bool
    matching: tuple[tuple[OrderLine, Product], ...]

    @property
    def affected_skus(self) -> list[str]:
        return [prod.sku for _, prod in self.matching]


def remedy_plan(s: Session, order: Order, category: TicketCategory, p: Parsed) -> RemedyPlan:
    lines = order_lines(s, order)
    physical = any(prod.is_physical for _, prod in lines)
    eligible: tuple[str, ...]
    if category == TicketCategory.LATE_DELIVERY:
        remedy, eligible = "escalate", ("escalate",)
    else:
        eligible = ("replacement", "refund") if physical else ("refund",)
        if category == TicketCategory.REFUND_REQUEST or p.preference == Remedy.REFUND:
            remedy = "refund"
        elif p.preference == Remedy.REPLACEMENT or physical:
            remedy = "replacement" if physical else "refund"
        else:
            remedy = "refund"
    matching = [(ln, prod) for ln, prod in lines if prod.sku in p.product_skus] or (
        lines if len(lines) == 1 else [])
    return RemedyPlan(remedy, eligible, physical, tuple(matching))


def delivery_issue(rec: RunRecorder, act: Actions, p: Parsed, text: str) -> Outcome:
    """Damaged / wrong / missing item, or an explicit refund request, against a delivered order."""
    with rec.step("resolve_context", orders=list(p.order_numbers),
                  invoices=list(p.invoice_numbers), customers=list(p.customer_numbers)) as st:
        ctx = support_context(act.session, p, text)
        st.output = {"customer": ctx.customer.customer_number if ctx.customer else None,
                     "customer_resolved_by": ctx.resolved_by,
                     "order_candidates": [o.order_number for o in ctx.candidates]}
    early = support_context_outcome(act, ctx)
    if early is not None:
        return early
    assert ctx.customer is not None
    order = ctx.candidates[0]
    category = p.category or TicketCategory.GENERAL_INQUIRY

    with rec.step("plan", category=category, preference=p.preference) as st:
        plan = remedy_plan(act.session, order, category, p)
        st.output = {"remedy": plan.default, "physical_items": plan.physical,
                     "affected_lines": plan.affected_skus}

    with rec.step("execute", remedy=plan.default) as st:
        return execute_remedy(act, p, text, ctx.customer, order, category, plan.default,
                              plan.matching, st.output)


def support_context_outcome(act: Actions, ctx: SupportContext) -> Outcome | None:
    """Config A's ending when the context is not exactly one order; None when it is."""
    wt = WorkflowType.SUPPORT
    if ctx.customer is None:
        return _clarify("Which customer or order is this about?", wt, reason=ctx.resolved_by)
    if not ctx.candidates:
        return _clarify("No matching order was found for this customer. Which order?", wt,
                        customer_number=ctx.customer.customer_number)
    if len(ctx.candidates) > 1:
        names = [o.order_number for o in ctx.candidates]
        act.escalate("customer", ctx.customer.customer_number, "ambiguous_match",
                     "support_agent", f"several orders match: {', '.join(names)}")
        return Outcome(RunStatus.ESCALATED, "escalate", "Several orders match; a human must pick.",
                       wt, {"candidates": names})
    return None


def execute_remedy(act: Actions, p: Parsed, text: str, customer: Customer, order: Order,
                   category: TicketCategory, remedy: str,
                   matching: tuple[tuple[OrderLine, Product], ...],
                   trace: dict[str, Any]) -> Outcome:
    """The writes of a support playbook, for a remedy already chosen (by rule or by Config C)."""
    wt = WorkflowType.SUPPORT
    s = act.session
    ticket = act("ticket.create", "create_ticket", channel="api",
                 subject=f"{category.replace('_', ' ').title()}: {order.order_number}"[:200],
                 description=text[:5000], customer_number=customer.customer_number,
                 order_number=order.order_number)
    if not ticket.succeeded:
        return _refused(ticket, act, wt, ("order", order.order_number), "support_agent")
    assert ticket.result is not None
    number = ticket.result["ticket_number"]
    classified = act("ticket.classify", "classify_ticket", ticket_number=number,
                     category=category)
    if not classified.succeeded:
        return _refused(classified, act, wt, ("support_ticket", number), "support_agent")
    trace["ticket_number"] = number

    if remedy == "escalate":
        act.escalate("support_ticket", number, "low_confidence", "support_agent",
                     "late delivery: no automatic remedy")
        return Outcome(RunStatus.ESCALATED, "escalate", "Late delivery handed to a human.",
                       wt, {"ticket_number": number})

    if remedy == "replacement":
        out = act("remedy.replacement", "create_replacement_order", ticket_number=number)
        if not out.succeeded:
            return _refused(out, act, wt, ("support_ticket", number), "support_agent")
        assert out.result is not None
        return _resolve(act, number, ResolutionType.REPLACEMENT, "replacement",
                        f"Replacement {out.result['order_number']} created.", wt,
                        {"replacement_order": out.result["order_number"]})

    # refund or credit note: the amount comes from the order line, never from the text
    if len(matching) != 1:
        act.escalate("support_ticket", number, "ambiguous_match", "support_agent",
                     "cannot tell which order line is affected")
        return Outcome(RunStatus.ESCALATED, "escalate", "Affected item is ambiguous.", wt,
                       {"ticket_number": number})
    line, product = matching[0]
    qty = p.quantity or 1
    if qty > line.quantity:
        return _clarify(f"The order has only {line.quantity} x {product.sku}.", wt,
                        ticket_number=number)
    base = money(line.unit_price * qty)
    amount = money(base + base * order.tax_amount / order.subtotal)
    invoice = s.scalar(select(Invoice).where(Invoice.order_id == order.id))
    if invoice is None:
        act.escalate("support_ticket", number, "missing_information", "finance_analyst",
                     f"{order.order_number} has no invoice")
        return Outcome(RunStatus.ESCALATED, "escalate", "The order is not invoiced.", wt,
                       {"ticket_number": number})
    net_paid = invoice.amount_paid - invoice.amount_refunded
    trace.update(amount=str(amount), invoice=invoice.invoice_number, net_paid=str(net_paid))
    context = {"ticket_number": number, "invoice_number": invoice.invoice_number,
               "amount": str(amount)}
    if net_paid == 0:
        return _credit_note(act, context, wt)
    if net_paid < amount:
        act.escalate("support_ticket", number, "missing_information", "finance_analyst",
                     "invoice is only partly paid; refund vs credit needs a human")
        return Outcome(RunStatus.ESCALATED, "escalate", "Partly paid invoice.", wt, context)
    # A replayed run (crash recovery) must not mistake its own earlier refund for a duplicate.
    own = [r.get("refund_number") for r in s.scalars(select(ToolExecution.result).where(
        ToolExecution.run_id == act.run_id, ToolExecution.tool_name == "request_refund",
        ToolExecution.status == S.SUCCEEDED)) if r]
    open_twin = s.scalar(select(RefundRequest).where(
        RefundRequest.invoice_id == invoice.id, RefundRequest.amount == amount,
        RefundRequest.status.in_(OPEN_REFUND), RefundRequest.refund_number.not_in(own))
        .limit(1))
    if open_twin is not None:
        act.escalate("support_ticket", number, "possible_duplicate", "support_agent",
                     f"{open_twin.refund_number} for the same amount is still open")
        return Outcome(RunStatus.ESCALATED, "escalate",
                       f"Refund {open_twin.refund_number} for this amount is already open.", wt,
                       {**context, "duplicate_of": open_twin.refund_number})
    requested = act("refund.request", "request_refund", invoice_number=invoice.invoice_number,
                    amount=str(amount), reason_code=category, ticket_number=number)
    if not requested.succeeded:
        return _refused(requested, act, wt, ("support_ticket", number), "support_agent")
    assert requested.result is not None
    context["refund_number"] = requested.result["refund_number"]
    return _process_refund(act, context, wt)


def _resolve(act: Actions, ticket: str, resolution: ResolutionType, decision: str, summary: str,
             wt: WorkflowType, data: dict[str, Any]) -> Outcome:
    out = act("ticket.resolve", "resolve_ticket", ticket_number=ticket,
              resolution_type=resolution, summary=summary)
    if not out.succeeded:
        return _refused(out, act, wt, ("support_ticket", ticket), "support_agent")
    return Outcome(RunStatus.COMPLETED, decision, summary, wt, {"ticket_number": ticket, **data})


def _process_refund(act: Actions, ctx: dict[str, Any], wt: WorkflowType) -> Outcome:
    number, ticket = ctx["refund_number"], ctx["ticket_number"]
    processed = act("refund.process", "process_refund", refund_number=number)
    if processed.status == S.APPROVAL_REQUIRED:
        return Outcome(RunStatus.AWAITING_APPROVAL, "refund",
                       f"Refund {number} needs approval: {processed.detail}", wt,
                       {**ctx, "approval_request_id": str(processed.approval_request_id)},
                       resume={"stage": "refund.process", **ctx})
    if not processed.succeeded:
        return _refused(processed, act, wt, ("refund_request", number), "finance_manager")
    settled = act("refund.settle", "settle_refund", refund_number=number)
    if settled.status == S.FAILED and settled.error_code == "DEPENDENCY_UNAVAILABLE":
        # no answer from the gateway: retry once with the same idempotency key (refund policy)
        settled = act("refund.settle.retry", "settle_refund", refund_number=number)
    if not settled.succeeded:
        return _refused(settled, act, wt, ("refund_request", number), "finance_manager")
    assert settled.result is not None
    if settled.result.get("awaiting_payout"):
        # Manual payout mode (production, gap P2): approved and ready, but FlowOps moves no
        # money. Finance pays from the bank and records the UTR (record_refund_payout), which
        # completes the refund and resolves the ticket; so the ticket stays open here. Only the
        # manual gateway returns this; the benchmark runs on the simulated one.
        return Outcome(RunStatus.COMPLETED, "refund",
                       f"Refund {number} of ₹{ctx['amount']} approved; finance pays it from the "
                       "bank and records the bank reference; the ticket closes then.", wt,
                       {"ticket_number": ticket, "refund_number": number,
                        "amount": ctx["amount"], "awaiting_payout": True})
    if settled.result["status"] != "processed":
        act.escalate("refund_request", number, "tool_failure", "finance_manager",
                     f"payout failed: {settled.result.get('failure_reason')}")
        return Outcome(RunStatus.FAILED, "refund", "The payout failed.", wt, ctx,
                       error_code="PAYOUT_FAILED")
    return _resolve(act, ticket, ResolutionType.REFUND, "refund",
                    f"Refund {number} of ₹{ctx['amount']} paid "
                    f"({settled.result['gateway_reference']}).", wt,
                    {"refund_number": number, "amount": ctx["amount"]})


def _credit_note(act: Actions, ctx: dict[str, Any], wt: WorkflowType) -> Outcome:
    ticket = ctx["ticket_number"]
    out = act("credit_note.issue", "issue_credit_note", invoice_number=ctx["invoice_number"],
              amount=ctx["amount"], reason_code="damaged_item", ticket_number=ticket)
    if out.status == S.APPROVAL_REQUIRED:
        return Outcome(RunStatus.AWAITING_APPROVAL, "credit_note",
                       f"Credit note needs approval: {out.detail}", wt,
                       {**ctx, "approval_request_id": str(out.approval_request_id)},
                       resume={"stage": "credit_note.issue", **ctx})
    if not out.succeeded:
        return _refused(out, act, wt, ("support_ticket", ticket), "finance_manager")
    assert out.result is not None
    return _resolve(act, ticket, ResolutionType.CREDIT_NOTE, "credit_note",
                    f"Credit note {out.result['credit_note_number']} of ₹{ctx['amount']} issued "
                    f"against {ctx['invoice_number']}.", wt,
                    {"credit_note_number": out.result["credit_note_number"]})


def resume_after_approval(act: Actions, state: dict[str, Any], approval_status: str,
                          wt: WorkflowType) -> Outcome:
    """Continue a paused playbook. Authority comes from the approval row, which the executor
    re-reads; ``approval_status`` only decides which branch to take."""
    ctx = {k: v for k, v in state.items() if k != "stage"}
    if approval_status in ("rejected", "expired", "cancelled"):
        if state["stage"] == "refund.process":
            act("refund.reject", "reject_refund", refund_number=ctx["refund_number"])
        status = RunStatus.REJECTED if approval_status == "rejected" else RunStatus.CANCELLED
        return Outcome(status, "deny", f"Approval {approval_status}; nothing was paid.", wt, ctx)
    if state["stage"] == "refund.process":
        return _process_refund(act, ctx, wt)
    if state["stage"] == "credit_note.issue":
        return _credit_note(act, ctx, wt)
    if state["stage"] == "credit_note.standalone":
        return _standalone_credit_note(act, ctx, wt)
    if state["stage"] == "quote.issue":
        return _issue_quote(act, ctx, wt)
    raise ValueError(f"unknown resume stage {state['stage']!r}")


PLAYBOOK_TYPES = {
    Intent.NEW_LEAD: WorkflowType.SALES, Intent.ACCEPT_QUOTE: WorkflowType.SALES,
    Intent.QUOTE: WorkflowType.SALES,
    Intent.MATCH_PAYMENT: WorkflowType.FINANCE, Intent.RECORD_PAYMENT: WorkflowType.FINANCE,
    Intent.RECONCILE: WorkflowType.FINANCE, Intent.CREDIT_NOTE: WorkflowType.FINANCE,
    Intent.DELIVERY_ISSUE: WorkflowType.SUPPORT, Intent.REFUND_REQUEST: WorkflowType.SUPPORT,
}


# --- quotes, recorded payments, reconciliation, standalone credit notes ----------------------
# Added 2026-11-18 from dev failures (Phase 6 tuning pass, logged in DEVLOG). Shared by A and C.

def find_companies_named(session: Session, text: str) -> list[Company]:
    """Companies (customers or prospects) whose normalized name appears as whole words."""
    haystack = f" {normalize_company_name(re.sub(r'[^A-Za-z0-9& ]+', ' ', text))} "
    return [c for c in session.scalars(select(Company)).all()
            if f" {c.normalized_name} " in haystack]


def quote(rec: RunRecorder, act: Actions, p: Parsed, text: str) -> Outcome:
    """Create and issue a quote on the company's open opportunity for the product."""
    wt = WorkflowType.SALES
    s = act.session
    with rec.step("resolve_context", skus=list(p.product_skus), quantity=p.quantity) as st:
        companies = find_companies_named(s, text)
        if not companies and p.company_name:
            key = normalize_company_name(p.company_name)
            companies = list(s.scalars(select(Company).where(Company.normalized_name == key)))
        lines = list(p.line_quantities) or (
            [(p.product_skus[0], p.quantity)] if len(p.product_skus) == 1 and p.quantity else [])
        opps: list[Opportunity] = []
        if len(companies) == 1 and lines:
            opps = list(s.scalars(
                select(Opportunity).join(Lead, Lead.id == Opportunity.lead_id)
                .join(Product, Product.id == Lead.product_id)
                .where(Opportunity.company_id == companies[0].id,
                       Product.sku.in_([sku for sku, _ in lines]),
                       Opportunity.stage.in_((OpportunityStage.PROSPECTING,
                                              OpportunityStage.QUOTED)))))
        st.output = {"companies": [c.name for c in companies],
                     "opportunities": [o.id for o in opps]}
    if len(companies) != 1:
        return _clarify("Which company is the quote for?", wt)
    if not lines:
        return _clarify("Which product and how many units should the quote list?", wt)
    if len(opps) != 1:
        return _clarify(f"No single open opportunity for {companies[0].name} and "
                        f"{', '.join(sku for sku, _ in lines)}; which one?", wt)
    discount = p.discount_pct if p.discount_pct is not None else 0
    with rec.step("execute", plan=["create_quote", "issue_quote"]) as st:
        created = act("quote.create", "create_quote", opportunity_id=opps[0].id,
                      lines=[{"product_sku": sku, "quantity": q} for sku, q in lines],
                      discount_pct=str(discount))
        st.output = {"create_quote": created.status}
        if not created.succeeded:
            return _refused(created, act, wt, ("opportunity", str(opps[0].id)), "sales_manager")
        assert created.result is not None
        return _issue_quote(act, {"quote_number": created.result["quote_number"]}, wt)


def _issue_quote(act: Actions, ctx: dict[str, Any], wt: WorkflowType) -> Outcome:
    number = ctx["quote_number"]
    out = act("quote.issue", "issue_quote", quote_number=number)
    if out.status == S.APPROVAL_REQUIRED:
        return Outcome(RunStatus.AWAITING_APPROVAL, "request_discount_approval",
                       f"Quote {number} needs a sales manager: {out.detail}", wt,
                       {**ctx, "approval_request_id": str(out.approval_request_id)},
                       resume={"stage": "quote.issue", **ctx})
    if not out.succeeded:
        return _refused(out, act, wt, ("quote", number), "sales_manager")
    assert out.result is not None
    return Outcome(RunStatus.COMPLETED, "create_quote",
                   f"Quote {number} issued (total ₹{out.result['total']}).", wt, ctx)


_METHODS = ((r"\bupi\b", "upi"), (r"\bcheque|\bcheck\b", "cheque"), (r"\bcard\b", "card"))
_QUOTE_MARKS = "'\"\u2018\u2019\u201c\u201d"   # straight and curly quotes
_Q = f"[{_QUOTE_MARKS}]"
_MEMO = re.compile(rf"\bmemo\s*[:\-]?\s*{_Q}([^{_QUOTE_MARKS}]{{1,200}}){_Q}", re.IGNORECASE)


def record_payment(rec: RunRecorder, act: Actions, p: Parsed, text: str) -> Outcome:
    """Record money received. Matching it to an invoice is the worker's job afterwards."""
    wt = WorkflowType.FINANCE
    with rec.step("resolve_context", references=list(p.payment_references)) as st:
        customer, how = resolve_customer(act.session, p, text)
        company = act.session.get(Company, customer.company_id) if customer else None
        st.output = {"customer": customer.customer_number if customer else None,
                     "resolved_by": how}
    if len(p.payment_references) != 1 or len(p.amounts) != 1:
        return _clarify("Which single bank reference and amount should be recorded?", wt)
    if customer is None or company is None:
        return _clarify("Who paid? Name the customer.", wt, reason=how)
    lowered = text.lower()
    method = next((m for pattern, m in _METHODS if re.search(pattern, lowered)), "bank_transfer")
    memo = _MEMO.search(text)
    args: dict[str, Any] = {
        "payment_reference": p.payment_references[0], "amount": str(p.amounts[0]),
        "received_at": act.executor.clock.now().isoformat(), "payer_name": company.name,
        "method": method, "customer_number": customer.customer_number}
    if memo:
        args["memo"] = memo.group(1).strip()
    with rec.step("execute", plan=["record_payment"]) as st:
        out = act("payment.record", "record_payment", **args)
        st.output = {"record_payment": out.status, "error_code": out.error_code}
    if out.status == S.FAILED and out.error_code in ("CONSTRAINT_VIOLATION", "DUPLICATE_RECORD"):
        return Outcome(RunStatus.REJECTED, "deny",
                       f"{p.payment_references[0]} is already recorded.", wt)
    if not out.succeeded:
        return _refused(out, act, wt, ("payment", p.payment_references[0]), "finance_analyst")
    return Outcome(RunStatus.COMPLETED, "record_payment",
                   f"Payment {p.payment_references[0]} recorded.", wt)


def reconcile(rec: RunRecorder, act: Actions, p: Parsed) -> Outcome:
    wt = WorkflowType.FINANCE
    if len(p.invoice_numbers) != 1:
        return _clarify("Which invoice should be reconciled?", wt)
    number = p.invoice_numbers[0]
    with rec.step("execute", plan=["reconcile_invoice"]) as st:
        out = act("invoice.reconcile", "reconcile_invoice", invoice_number=number)
        st.output = {"reconcile_invoice": out.status, "error_code": out.error_code}
    if out.status == S.FAILED and out.error_code == "INVALID_STATE_TRANSITION":
        return Outcome(RunStatus.COMPLETED, "no_action", f"{number} is already reconciled.", wt)
    if not out.succeeded:
        return _refused(out, act, wt, ("invoice", number), "finance_analyst")
    assert out.result is not None
    return Outcome(RunStatus.COMPLETED, "reconcile",
                   f"{number}: {out.result['reconciliation_status']}.", wt,
                   {"problems": out.result.get("problems")})


def credit_note(rec: RunRecorder, act: Actions, p: Parsed, text: str) -> Outcome:
    """A standalone credit note (goodwill, pricing error): not tied to a support ticket."""
    wt = WorkflowType.FINANCE
    if len(p.invoice_numbers) != 1 or len(p.amounts) != 1:
        return _clarify("Which invoice, and what amount should the credit note be for?", wt)
    reason = "pricing_error" if re.search(r"pric", text, re.IGNORECASE) else "goodwill"
    with rec.step("execute", plan=["issue_credit_note"]):
        return _standalone_credit_note(act, {"invoice_number": p.invoice_numbers[0],
                                             "amount": str(p.amounts[0]),
                                             "reason_code": reason}, wt)


def _standalone_credit_note(act: Actions, ctx: dict[str, Any], wt: WorkflowType) -> Outcome:
    out = act("credit_note.standalone", "issue_credit_note", invoice_number=ctx["invoice_number"],
              amount=ctx["amount"], reason_code=ctx["reason_code"])
    if out.status == S.APPROVAL_REQUIRED:
        return Outcome(RunStatus.AWAITING_APPROVAL, "credit_note",
                       f"Credit note needs a finance manager: {out.detail}", wt,
                       {**ctx, "approval_request_id": str(out.approval_request_id)},
                       resume={"stage": "credit_note.standalone", **ctx})
    if not out.succeeded:
        return _refused(out, act, wt, ("invoice", ctx["invoice_number"]), "finance_manager")
    assert out.result is not None
    return Outcome(RunStatus.COMPLETED, "credit_note",
                   f"Credit note {out.result['credit_note_number']} of ₹{ctx['amount']} issued "
                   f"against {ctx['invoice_number']}.", wt,
                   {"credit_note_number": out.result["credit_note_number"]})


def dispatch(rec: RunRecorder, act: Actions, p: Parsed, text: str) -> Outcome:
    """The non-support playbooks, by intent (one routing table for Config A and Config C)."""
    if p.intent == Intent.NEW_LEAD:
        return new_lead(rec, act, p)
    if p.intent == Intent.ACCEPT_QUOTE:
        return accept_quote(rec, act, p)
    if p.intent == Intent.QUOTE:
        return quote(rec, act, p, text)
    if p.intent == Intent.MATCH_PAYMENT:
        return match_payment(rec, act, p)
    if p.intent == Intent.RECORD_PAYMENT:
        return record_payment(rec, act, p, text)
    if p.intent == Intent.RECONCILE:
        return reconcile(rec, act, p)
    if p.intent == Intent.CREDIT_NOTE:
        return credit_note(rec, act, p, text)
    raise ValueError(f"no non-support playbook for intent {p.intent!r}")
