"""Shared harness for Config C tests: a scripted model, the graph, approvals and restarts.

Used by ``test_config_c.py`` (graph edges) and ``test_failure_matrix.py`` (Phase 7: final run
status *and* database state for every failure in the specification's list).

Seed facts: ORD-1001 (CUST-1001 "ABC Technologies", 10 x HW-SCN at ₹12,000, delivered
2026-10-08, INV-1001 paid); ORD-1002 (CUST-1001, HW-POS, INV-1002 unpaid); ORD-1005 (CUST-1004,
3 x HW-SCN, delivered 2026-10-15, paid). Clock frozen at 2026-10-20.
"""

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.approvals.service import decide
from app.core.clock import FrozenClock
from app.database.session import get_engine
from app.gateway.simulated import SimulatedGateway
from app.llm.base import LlmRequest
from app.llm.scripted import ScriptedClient
from app.models import ApprovalRequest, User, WorkflowRun, WorkflowStep
from app.models.enums import RunStatus
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor
from app.workflows.config_c.driver import ConfigC

NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)
Edge = tuple[str, str]

# --- scripted model replies ----------------------------------------------------------------------

def understanding(intent: str = "support.delivery_issue", **fields: Any) -> dict[str, Any]:
    return {"intent": intent, **fields}


def option(option_id: str | None) -> dict[str, Any]:
    return {"option_id": option_id, "reason": "matches what the customer asked for"}


def first_candidate(request: LlmRequest) -> dict[str, Any]:
    """Pick the first id the sent schema offers (order-independent)."""
    assert request.json_schema is not None
    offered = request.json_schema["properties"]["choice_id"]["anyOf"][0]["enum"]
    return {"choice_id": offered[0], "reason": "first listed"}


def candidate_delivered(date: str) -> Any:
    """Pick the listed candidate delivered on ``date`` (read from the prompt's facts)."""
    def pick(request: LlmRequest) -> dict[str, Any]:
        lines = [ln for ln in request.messages[0].content.splitlines() if date in ln]
        assert len(lines) == 1, lines
        return {"choice_id": re.search(r'"id": "([A-Z]+-\d+)"', lines[0]).group(1),  # type: ignore[union-attr]
                "reason": f"delivered {date}"}
    return pick


EXPLAINED = {"explanation": "The request was handled as described in the summary."}


# --- harness ------------------------------------------------------------------------------------

@dataclass
class Harness:
    db: Session
    checkpointer: Any
    clock: FrozenClock = field(default_factory=lambda: FrozenClock(NOW))
    edges: list[Edge] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.gateway = SimulatedGateway(get_engine("app", test=True))
        self.llm = ScriptedClient()

    def config(self, llm: Any = "default") -> ConfigC:
        """A new graph instance each call: resuming with a fresh one is a process restart."""
        executor = ToolExecutor(default_registry(), clock=self.clock, gateway=self.gateway)
        return ConfigC(executor, clock=self.clock, llm=self.llm if llm == "default" else llm,
                       checkpointer=self.checkpointer,
                       observe=lambda node, route: self.edges.append((node, route)))

    def user(self, email: str) -> User:
        found = self.db.scalar(select(User).where(User.email == email))
        assert found is not None
        return found

    def run(self, text: str, *replies: Any, who: str = "support.agent1@flowops.local",
            llm: Any = "default") -> WorkflowRun:
        self.llm.push(*replies)
        return self.config(llm).submit(self.db, actor=self.user(who), text=text)

    def approval(self, run: WorkflowRun) -> ApprovalRequest:
        found = self.db.scalar(select(ApprovalRequest)
                               .where(ApprovalRequest.requested_by_run_id == run.id))
        assert found is not None
        return found

    def decide(self, run: WorkflowRun, decision: str = "approve") -> None:
        decide(self.db, approval_id=self.approval(run).id,
               decider=self.user("finance.manager1@flowops.local"), decision=decision,
               note=None, clock=self.clock)
        self.db.commit()

    def resume(self, run: WorkflowRun, *replies: Any) -> WorkflowRun:
        self.llm.push(*replies)
        return self.config().resume(self.db, run_id=run.id)     # new instance: a restart

    def nodes(self, run: WorkflowRun) -> list[str]:
        return list(self.db.scalars(select(WorkflowStep.node).where(WorkflowStep.run_id == run.id)
                                    .order_by(WorkflowStep.seq)))


# --- shared requests -------------------------------------------------------------------------

REFUND_TEXT = ("ABC Technologies says one scanner kit on ORD-1001 arrived cracked. They want "
               "their money back, not a replacement.")
REFUND_UNDERSTOOD = understanding(order_numbers=["ORD-1001"], category="damaged_item",
                                  preference="refund", product_skus=["HW-SCN"],
                                  rejected_remedies=["replacement"], company_name=None)
REPLACE_TEXT = "The barcode scanner kit from ORD-1005 arrived damaged"
REPLACE_UNDERSTOOD = understanding(order_numbers=["ORD-1005"], category="damaged_item",
                                   product_skus=["HW-SCN"])
AMBIGUOUS_TEXT = "ABC Technologies says something arrived damaged"
# Names something true of one order only (its delivery date), so a pick has evidence.
DATED_TEXT = "ABC Technologies says the delivery of 2026-10-08 arrived damaged"


def to_approval(h: Harness) -> WorkflowRun:
    run = h.run(REFUND_TEXT, REFUND_UNDERSTOOD, option("refund"))
    assert run.status == RunStatus.AWAITING_APPROVAL, run.outcome
    return run

