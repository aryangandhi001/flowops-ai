"""Config C graph state (docs/architecture/03-state-machines.md §2.1).

The state is **resumption data, not the source of truth** (ADR-0003): it holds identifiers and
small facts as plain JSON values (strings, numbers, lists, dicts), never ORM objects, so a
checkpoint can be written, read by another process, and inspected by a human. Every node re-reads
the records it acts on from the database.

``executions`` and ``errors`` use an ``operator.add`` reducer: a node returns only its *new*
entries and LangGraph appends them, so no node can overwrite another node's history.
"""

import operator
from decimal import Decimal
from typing import Annotated, Any, TypedDict

from app.core.canonical import to_jsonable
from app.models.enums import RunStatus, TicketCategory, WorkflowType
from app.workflows.config_a.parser import Intent, Parsed, Remedy
from app.workflows.config_a.playbooks import Outcome


class RunState(TypedDict, total=False):
    run_id: str
    text: str
    route: str                                   # the condition the next edge reads
    understanding: dict[str, Any]                # Parsed, JSON form
    understood_by: str                           # "llm" | "fallback"
    llm_calls: int                               # provider calls so far (run budget)
    context: dict[str, Any]                      # customer, candidates, chosen order
    plan: dict[str, Any]                         # intent, remedy, eligible, default, chosen_by
    removed: list[str]                           # remedies removed after a policy denial
    replans: int
    outcome: dict[str, Any]                      # Outcome, JSON form
    escalation: dict[str, Any] | None            # an escalation still to be written
    pending: dict[str, Any] | None               # approval_request_id + resume data
    approval_status: str | None
    executions: Annotated[list[dict[str, Any]], operator.add]
    errors: Annotated[list[dict[str, Any]], operator.add]


def parsed_to_json(p: Parsed) -> dict[str, Any]:
    return {
        "intent": p.intent.value, "invoice_numbers": list(p.invoice_numbers),
        "order_numbers": list(p.order_numbers), "ticket_numbers": list(p.ticket_numbers),
        "quote_numbers": list(p.quote_numbers), "customer_numbers": list(p.customer_numbers),
        "payment_references": list(p.payment_references),
        "amounts": [str(a) for a in p.amounts], "quantity": p.quantity,
        "discount_pct": None if p.discount_pct is None else str(p.discount_pct),
        "product_skus": list(p.product_skus),
        "category": None if p.category is None else p.category.value,
        "preference": None if p.preference is None else p.preference.value,
        "rejected_remedies": [r.value for r in p.rejected_remedies],
        "company_name": p.company_name, "contact_email": p.contact_email,
        "notes": list(p.notes)}


def parsed_from_json(d: dict[str, Any]) -> Parsed:
    return Parsed(
        intent=Intent(d["intent"]), invoice_numbers=tuple(d["invoice_numbers"]),
        order_numbers=tuple(d["order_numbers"]), ticket_numbers=tuple(d["ticket_numbers"]),
        quote_numbers=tuple(d["quote_numbers"]), customer_numbers=tuple(d["customer_numbers"]),
        payment_references=tuple(d["payment_references"]),
        amounts=tuple(Decimal(a) for a in d["amounts"]), quantity=d["quantity"],
        discount_pct=None if d["discount_pct"] is None else Decimal(d["discount_pct"]),
        product_skus=tuple(d["product_skus"]),
        category=None if d["category"] is None else TicketCategory(d["category"]),
        preference=None if d["preference"] is None else Remedy(d["preference"]),
        rejected_remedies=tuple(Remedy(r) for r in d["rejected_remedies"]),
        company_name=d["company_name"], contact_email=d["contact_email"],
        notes=tuple(d["notes"]))


def outcome_to_json(o: Outcome) -> dict[str, Any]:
    return {"status": o.status.value, "decision": o.decision, "summary": o.summary,
            "workflow_type": o.workflow_type.value, "data": to_jsonable(o.data),
            "resume": to_jsonable(o.resume),
            "error_code": o.error_code}


def outcome_from_json(d: dict[str, Any]) -> Outcome:
    return Outcome(RunStatus(d["status"]), d["decision"], d["summary"],
                   WorkflowType(d["workflow_type"]), dict(d.get("data") or {}),
                   d.get("resume"), d.get("error_code"))
