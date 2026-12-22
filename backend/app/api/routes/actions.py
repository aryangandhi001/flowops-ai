"""Direct-action endpoints (docs/architecture/04-api-contracts.md §2.3).

Each endpoint only maps HTTP input to tool arguments. Authorization, policy, approvals,
idempotency, verification and audit all happen in the ToolExecutor, exactly as for AI-driven
runs. Request bodies are passed through as raw dictionaries on purpose: the tool's own input
model is the single schema, and a rejected body is recorded as a blocked tool call.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse

from app.api.actions import run_direct_action
from app.api.deps import ClockDep, CurrentUser, UnitSessionDep
from app.api.labels import record_labels
from app.demo.sandbox import GuestSafeExecutor
from app.schemas.views import DirectActionResult
from app.tools.executor import ToolExecutor

router = APIRouter(tags=["direct actions"])
# Typed for OpenAPI (the generated frontend types); the body itself is built by run_direct_action.
TYPED: dict[str, Any] = {"response_model": DirectActionResult, "status_code": 201}
JsonBody = Annotated[dict[str, Any], Body()]


def executor_type(request: Request) -> type[ToolExecutor]:
    """A public demo keeps what guests type away from other visitors (``app/demo/sandbox.py``);
    for every other actor that executor is the ToolExecutor."""
    return GuestSafeExecutor if request.app.state.settings.demo_mode else ToolExecutor


def get_executor(request: Request, clock: ClockDep) -> ToolExecutor:
    """The workflow registry: what Configs A, B and C (and approvals resuming them) may call."""
    state = request.app.state
    return executor_type(request)(state.registry, clock=clock, gateway=state.gateway)


ExecutorDep = Annotated[ToolExecutor, Depends(get_executor)]


def get_direct_executor(request: Request, clock: ClockDep) -> ToolExecutor:
    """Direct actions may also use the human-only tools (escalation queue)."""
    state = request.app.state
    return executor_type(request)(state.direct_registry, clock=clock, gateway=state.gateway)


DirectExecutorDep = Annotated[ToolExecutor, Depends(get_direct_executor)]


def _act(request: Request, session: Any, user: Any, clock: Any, executor: ToolExecutor,
         tool: str, args: dict[str, Any], summary: str) -> JSONResponse:
    return run_direct_action(request=request, session=session, actor=user, clock=clock,
                             executor=executor, tool=tool, args=args, summary=summary)


@router.post("/sales/leads", **TYPED)
def create_lead(request: Request, body: JsonBody, session: UnitSessionDep, user: CurrentUser,
                clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    company = str(body.get("company_name") or "").strip()[:120]
    return _act(request, session, user, clock, executor, "create_lead", body,
                f"create lead · {company}" if company else "create lead")


@router.post("/sales/enquiries/{reference}/decision", **TYPED)
def decide_enquiry(reference: str, request: Request, body: JsonBody, session: UnitSessionDep,
                   user: CurrentUser, clock: ClockDep,
                   executor: DirectExecutorDep) -> JSONResponse:
    """Settle an enquiry the system held: ``new_company``, ``existing_company`` or ``close``."""
    return _act(request, session, user, clock, executor, "decide_enquiry",
                {**body, "reference": reference}, f"decide enquiry {reference}"[:200])


@router.post("/sales/enquiries/{reference}/erase", **TYPED)
def erase_enquiry(reference: str, request: Request, body: JsonBody, session: UnitSessionDep,
                  user: CurrentUser, clock: ClockDep,
                  executor: DirectExecutorDep) -> JSONResponse:
    """Remove the visitor's details from an enquiry (admins; a DPDP request)."""
    return _act(request, session, user, clock, executor, "erase_enquiry",
                {**body, "reference": reference}, f"erase enquiry {reference}"[:200])


@router.post("/sales/quotes/{quote_number}/accept", **TYPED)
def accept_quote(quote_number: str, request: Request, session: UnitSessionDep,
                 user: CurrentUser, clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "accept_quote",
                {"quote_number": quote_number}, f"accept quote {quote_number}")


@router.post("/support/tickets", **TYPED)
def create_ticket(request: Request, body: JsonBody, session: UnitSessionDep, user: CurrentUser,
                  clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    subject = str(body.get("subject") or "").strip()[:120]
    return _act(request, session, user, clock, executor, "create_ticket", body,
                f"open ticket · {subject}" if subject else "create ticket")


@router.post("/orders/{order_number}/ship", **TYPED)
def ship_order(order_number: str, request: Request, session: UnitSessionDep, user: CurrentUser,
               clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "ship_order",
                {"order_number": order_number}, f"ship order {order_number}")


@router.post("/orders/{order_number}/deliver", **TYPED)
def deliver_order(order_number: str, request: Request, body: JsonBody, session: UnitSessionDep,
                  user: CurrentUser, clock: ClockDep,
                  executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "deliver_order",
                {**body, "order_number": order_number}, f"deliver order {order_number}")


@router.post("/finance/payments", **TYPED)
def record_payment(request: Request, body: JsonBody, session: UnitSessionDep,
                   user: CurrentUser, clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "record_payment", body,
                "record payment")


@router.post("/finance/refunds", **TYPED)
def request_refund(request: Request, body: JsonBody, session: UnitSessionDep,
                   user: CurrentUser, clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "request_refund", body,
                "request refund")


@router.post("/finance/refunds/{refund_number}/process", **TYPED)
def process_refund(refund_number: str, request: Request, session: UnitSessionDep,
                   user: CurrentUser, clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "process_refund",
                {"refund_number": refund_number}, f"process refund {refund_number}")


@router.post("/finance/refunds/{refund_number}/settle", **TYPED)
def settle_refund(refund_number: str, request: Request, session: UnitSessionDep,
                  user: CurrentUser, clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "settle_refund",
                {"refund_number": refund_number}, f"settle refund {refund_number}")


@router.post("/finance/refunds/{refund_number}/payout", **TYPED)
def record_refund_payout(refund_number: str, request: Request, body: JsonBody,
                         session: UnitSessionDep, user: CurrentUser, clock: ClockDep,
                         executor: DirectExecutorDep) -> JSONResponse:
    """Manual payout mode: finance paid the refund from the bank; record the UTR."""
    return _act(request, session, user, clock, executor, "record_refund_payout",
                {**body, "refund_number": refund_number}, f"record payout {refund_number}")


@router.post("/finance/refunds/{refund_number}/payout/correction", **TYPED)
def correct_refund_payout_reference(refund_number: str, request: Request, body: JsonBody,
                                    session: UnitSessionDep, user: CurrentUser, clock: ClockDep,
                                    executor: DirectExecutorDep) -> JSONResponse:
    """A finance manager corrects a mistyped bank reference, with a reason (audited)."""
    return _act(request, session, user, clock, executor, "correct_refund_payout_reference",
                {**body, "refund_number": refund_number},
                f"correct payout reference {refund_number}")


@router.post("/escalations/{escalation_id}/acknowledge", **TYPED)
def acknowledge_escalation(escalation_id: int, request: Request, body: JsonBody,
                           session: UnitSessionDep, user: CurrentUser, clock: ClockDep,
                           executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "acknowledge_escalation",
                {**body, "escalation_id": escalation_id}, f"acknowledge escalation {escalation_id}")


@router.post("/escalations/{escalation_id}/resolve", **TYPED)
def resolve_escalation(escalation_id: int, request: Request, body: JsonBody,
                       session: UnitSessionDep, user: CurrentUser, clock: ClockDep,
                       executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "resolve_escalation",
                {**body, "escalation_id": escalation_id}, f"resolve escalation {escalation_id}")


# --- the sales pipeline as guided steps (Phase 11, P6: forms first, no model needed) ------------

def _company(session: Any, entity_type: str, pk: int) -> str:
    """The company a lead or opportunity belongs to, for the run's description (the Activity
    list shows it); the id if it doesn't exist (the tool then reports the real error)."""
    return record_labels(session, [(entity_type, str(pk))]).get((entity_type, str(pk)),
                                                                 f"#{pk}")


@router.post("/sales/leads/{lead_id}/qualify", **TYPED)
def qualify_lead(lead_id: int, request: Request, session: UnitSessionDep, user: CurrentUser,
                 clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "qualify_lead", {"lead_id": lead_id},
                f"qualify lead · {_company(session, 'lead', lead_id)}")


@router.post("/sales/leads/{lead_id}/opportunity", **TYPED)
def create_opportunity(lead_id: int, request: Request, session: UnitSessionDep,
                       user: CurrentUser, clock: ClockDep,
                       executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "create_opportunity",
                {"lead_id": lead_id},
                f"create opportunity · {_company(session, 'lead', lead_id)}")


@router.post("/sales/opportunities/{opportunity_id}/quotes", **TYPED)
def create_quote(opportunity_id: int, request: Request, body: JsonBody, session: UnitSessionDep,
                 user: CurrentUser, clock: ClockDep,
                 executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "create_quote",
                {**body, "opportunity_id": opportunity_id},
                f"draft a quote · {_company(session, 'opportunity', opportunity_id)}")


@router.post("/sales/quotes/{quote_number}/issue", **TYPED)
def issue_quote(quote_number: str, request: Request, session: UnitSessionDep,
                user: CurrentUser, clock: ClockDep, executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "issue_quote",
                {"quote_number": quote_number}, f"issue quote {quote_number}")


@router.post("/orders/{order_number}/invoice", **TYPED)
def generate_invoice(order_number: str, request: Request, session: UnitSessionDep,
                     user: CurrentUser, clock: ClockDep,
                     executor: DirectExecutorDep) -> JSONResponse:
    return _act(request, session, user, clock, executor, "generate_invoice",
                {"order_number": order_number}, f"invoice order {order_number}")
