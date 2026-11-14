"""The Config C orchestration graph (docs/architecture/03-state-machines.md Figure 3.2, ADR-0003).

The graph is built from one table, :data:`EDGES`: for every node with a conditional exit, the
``route`` values it may return and the node each leads to. The same table drives the tests that
exercise every conditional edge, so the drawing, the code and the tests cannot drift apart.

LangGraph is used for what it is good at here: explicit conditional edges, an append-only state
with reducers, and a durable pause (``interrupt()`` + PostgreSQL checkpoint) at
``await_approval`` that survives a process restart. Business logic stays in the playbooks, the
policy engine and the ToolExecutor, none of which import LangGraph.
"""

from collections.abc import Callable, Hashable
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import RetryPolicy
from sqlalchemy.exc import OperationalError

from app.workflows.config_c import nodes
from app.workflows.config_c.nodes import Deps
from app.workflows.config_c.state import RunState

RECURSION_LIMIT = 25          # 05 §6: final backstop against runaway loops

# node -> {route value -> next node}. Nodes not listed here have a fixed exit.
EDGES: dict[str, dict[str, str]] = {
    "validate_input": {"understand": "understand", "reject": "reject"},
    "understand": {"resolve_context": "resolve_context", "clarify": "clarify",
                   "escalate": "escalate"},
    "resolve_context": {"plan": "plan", "disambiguate": "disambiguate", "clarify": "clarify"},
    "disambiguate": {"plan": "plan", "escalate": "escalate"},
    "plan": {"check_policy": "check_policy"},
    "check_policy": {"execute": "execute", "plan": "plan", "reject": "reject"},
    "execute": {"verify": "verify", "await_approval": "await_approval", "escalate": "escalate",
                "reject": "reject", "cancel": "cancel", "clarify": "clarify", "fail": "fail"},
    "await_approval": {"execute": "execute", "await_approval": "await_approval"},
    "verify": {"finalize": "finalize", "fail": "fail"},
}
TERMINALS = ("finalize", "clarify", "escalate", "reject", "cancel", "fail")

NODES = {
    "validate_input": nodes.validate_input, "understand": nodes.understand,
    "resolve_context": nodes.resolve_context, "disambiguate": nodes.disambiguate,
    "plan": nodes.plan, "check_policy": nodes.check_policy, "execute": nodes.execute,
    "await_approval": nodes.await_approval, "verify": nodes.verify, "finalize": nodes.finalize,
    "clarify": nodes.clarify, "escalate": nodes.escalate, "reject": nodes.reject,
    "cancel": nodes.cancel, "fail": nodes.fail,
}

# A lost database connection inside ``execute`` is retried: the executor's operation keys make
# a repeated call a replay, never a second write (01 §8.4 "DB connection lost mid-transaction").
EXECUTE_RETRY = RetryPolicy(max_attempts=3, initial_interval=0.2, retry_on=OperationalError)


Observer = Callable[[str, str], None]


def _router(node: str, observe: Observer | None) -> Callable[[RunState], str]:
    def route(state: RunState) -> str:
        value = state["route"]
        if observe is not None:
            observe(node, value)          # tests record (node, route) to prove edge coverage
        return value
    return route


def build_graph(checkpointer: BaseCheckpointSaver[Any] | None, *,
                observe: Observer | None = None
                ) -> CompiledStateGraph[RunState, Deps, RunState, RunState]:
    builder = StateGraph(RunState, context_schema=Deps)
    for name, fn in NODES.items():
        builder.add_node(name, fn,
                         retry_policy=EXECUTE_RETRY if name == "execute" else None)
    builder.add_edge(START, "validate_input")
    for name, routes in EDGES.items():
        path_map: dict[Hashable, str] = {key: node for key, node in routes.items()}
        builder.add_conditional_edges(name, _router(name, observe), path_map)
    for name in TERMINALS:
        builder.add_edge(name, END)
    return builder.compile(checkpointer=checkpointer)
