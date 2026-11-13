"""Persist :class:`~app.llm.structured.CallRecord` rows as ``llm_calls``.

Kept apart from :mod:`app.llm.structured` so the call logic has no database dependency (it is
unit-tested without PostgreSQL) and the caller decides the transaction: the run recorder commits
these rows with the step they belong to.
"""

import uuid
from collections.abc import Iterable
from decimal import Decimal

from sqlalchemy.orm import Session

from app.llm.structured import CallRecord
from app.models import LlmCall, WorkflowRun


def persist_calls(session: Session, calls: Iterable[CallRecord], *, run_id: uuid.UUID | None,
                  step_id: int | None = None) -> Decimal:
    """Add one ``llm_calls`` row per call, add their cost to the run, return that cost."""
    total = Decimal("0")
    for c in calls:
        session.add(LlmCall(
            run_id=run_id, step_id=step_id, provider=c.provider, model=c.model[:100],
            purpose=c.purpose, prompt_version=c.prompt_version,
            input_tokens=c.usage.input_tokens, output_tokens=c.usage.output_tokens,
            cache_read_tokens=c.usage.cache_read_tokens, latency_ms=c.latency_ms,
            cost_usd=c.cost_usd, status=c.status, attempt=c.attempt,
            request_hash=c.request_hash, output_json=c.output_json, error_detail=c.error_detail))
        total += c.cost_usd
    if run_id is not None and total:
        run = session.get_one(WorkflowRun, run_id)
        run.llm_cost_usd = (run.llm_cost_usd or Decimal("0")) + total
    session.flush()
    return total
