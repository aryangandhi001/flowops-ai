"""Human-only tools: working the escalation queue (acknowledge, then resolve with a note).

These are **not** in the workflow registry (``catalog.default_registry``) that Configs A, B and C
and the benchmark use, so adding them changes neither Config B's prompt nor any benchmarked
behaviour. They exist in ``catalog.direct_action_registry`` for the API and dashboard, where they
still run through the ToolExecutor (idempotency, audit chain, verification) like every write.

Who may act on an escalation (docs/architecture/05-security-approvals.md §2):

* a member of the queue it is assigned to (``actor.role == assigned_role``), or
* a holder of ``escalation.resolve`` (sales/finance managers, admins): any queue.

Resolving needs a note saying what was done, because "resolved" without an explanation is not
evidence of anything.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import ForbiddenError, NotFoundError
from app.core.security import Permission, has_permission
from app.models import Escalation
from app.models.enums import EscalationStatus
from app.services.governance.states import ESCALATION
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, ToolSpec


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    escalation_id: Annotated[int, Field(gt=0)]


class AcknowledgeArgs(_Args):
    note: Annotated[str, Field(max_length=1000)] = ""


class ResolveArgs(_Args):
    outcome: Literal["handled", "no_action_needed", "duplicate", "cannot_fix"]
    resolution_note: Annotated[str, Field(min_length=3, max_length=2000)]


def _load_for(ctx: ToolContext, escalation_id: int) -> Escalation:
    row = ctx.session.get(Escalation, escalation_id, with_for_update=True)
    if row is None:
        raise NotFoundError(f"no escalation {escalation_id}")
    if row.assigned_role != ctx.actor.role and not has_permission(ctx.actor.role,
                                                                  Permission.ESCALATION_RESOLVE):
        raise ForbiddenError(f"this escalation is for the {row.assigned_role.value} queue; "
                             "only that queue or a role with escalation.resolve may act on it")
    return row


def _acknowledge(ctx: ToolContext, a: AcknowledgeArgs) -> HandlerResult:
    row = _load_for(ctx, a.escalation_id)
    ESCALATION.apply(row, EscalationStatus.ACKNOWLEDGED)
    row.details = {**row.details, "acknowledged_by": ctx.actor.id,
                   "acknowledged_at": ctx.clock.now().isoformat(),
                   **({"acknowledge_note": a.note} if a.note else {})}
    return HandlerResult("escalation", row.id, {"escalation_id": row.id, "status": row.status})


def _resolve(ctx: ToolContext, a: ResolveArgs) -> HandlerResult:
    row = _load_for(ctx, a.escalation_id)
    ESCALATION.apply(row, EscalationStatus.RESOLVED)
    row.resolved_by = ctx.actor.id
    row.resolved_at = ctx.clock.now()
    row.resolution_note = a.resolution_note
    row.details = {**row.details, "outcome": a.outcome}
    return HandlerResult("escalation", row.id, {"escalation_id": row.id, "status": row.status,
                                                "outcome": a.outcome})


def _status_is(expected: EscalationStatus):  # type: ignore[no-untyped-def]
    def check(ctx: ToolContext, _a: object, r: HandlerResult) -> list[str]:
        row = ctx.session.get(Escalation, r.entity_id, populate_existing=True)
        ok = row is not None and row.status == expected and (
            expected != EscalationStatus.RESOLVED or (row.resolved_by == ctx.actor.id
                                                      and row.resolution_note))
        return [] if ok else [f"escalation is not {expected.value}"]
    return check


ACKNOWLEDGE_ESCALATION = ToolSpec(
    name="acknowledge_escalation",
    description="Take an escalation: mark it acknowledged so others see it is being handled.",
    input_model=AcknowledgeArgs, permission=Permission.ESCALATION_ACKNOWLEDGE,
    entity_type="escalation", handler=_acknowledge,
    postconditions=_status_is(EscalationStatus.ACKNOWLEDGED))

RESOLVE_ESCALATION = ToolSpec(
    name="resolve_escalation",
    description="Close an escalation with an outcome and a note saying what was done.",
    input_model=ResolveArgs, permission=Permission.ESCALATION_ACKNOWLEDGE,
    entity_type="escalation", handler=_resolve,
    postconditions=_status_is(EscalationStatus.RESOLVED))
