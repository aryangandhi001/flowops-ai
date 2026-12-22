"""Tools available in every department."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, WithJsonSchema
from sqlalchemy import select

from app.core.security import Permission, Role
from app.models import Escalation
from app.models.enums import EscalationReason, EscalationStatus
from app.tools.context import ToolContext
from app.tools.registry import HandlerResult, ToolSpec


def _staffed(role: Role) -> Role:
    if role == Role.GUEST:
        raise ValueError("a case goes to a staff role")
    return role


# The schema is what the model's prompt shows (Config B). It lists the roles by hand, because a
# demo guest (Phase 14) is a role but never works a queue, and the benchmarked prompt must not move.
QueueRole = Annotated[Role, AfterValidator(_staffed), WithJsonSchema(
    {"type": "string", "enum": [r.value for r in Role if r != Role.GUEST]})]


class EscalateArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    entity_type: Annotated[str, Field(min_length=2, max_length=40, pattern=r"^[a-z_]+$")]
    entity_id: Annotated[str, Field(min_length=1, max_length=64)]
    reason_code: EscalationReason
    assigned_role: QueueRole
    summary: Annotated[str, Field(max_length=500)] = ""


def _escalate(ctx: ToolContext, a: EscalateArgs) -> HandlerResult:
    # One open escalation per (entity, reason): a retry returns the existing one.
    existing = ctx.session.scalar(select(Escalation).where(
        Escalation.entity_type == a.entity_type, Escalation.entity_id == a.entity_id,
        Escalation.reason_code == a.reason_code, Escalation.status == EscalationStatus.OPEN))
    row = existing or Escalation(
        workflow_run_id=ctx.run_id, entity_type=a.entity_type, entity_id=a.entity_id,
        reason_code=a.reason_code, assigned_role=a.assigned_role,
        details={"summary": a.summary})
    if existing is None:
        ctx.session.add(row)
        ctx.session.flush()
    return HandlerResult("escalation", row.id, {
        "escalation_id": row.id, "reason_code": row.reason_code,
        "assigned_role": row.assigned_role, "reused": existing is not None})


ESCALATE_CASE = ToolSpec(
    name="escalate_case", description="Hand a decision to a human queue with a reason code.",
    input_model=EscalateArgs, permission=Permission.ESCALATION_CREATE,
    entity_type="escalation", handler=_escalate)
