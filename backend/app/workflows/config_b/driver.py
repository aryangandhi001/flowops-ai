"""Config B: a basic LLM tool-calling loop (docs/architecture/01-architecture.md §4, ``06``).

The ablation baseline "C minus the control layer": the model reads the request and the policies
as text, chooses any tool in any order, and writes the arguments itself. Every write goes through
the **reduced** executor (validation, RBAC, domain checks, database constraints, audit) but with
no policy engine, no approval gate, no idempotent replay and no verification. B is meant to be a
competent naive implementation, not a strawman: same model, same structured-output machinery
(retry, one repair), same tools, the policy values in its prompt, a turn budget.

Tool calls use a JSON action protocol ({"action": "call_tool", "tool": ..., "args": {...}})
through :func:`app.llm.structured.call_structured`, with the tool name constrained to the catalog
by the sent schema. Native function calling would be the alternative; the JSON protocol keeps
every provider on the same code path, which matters for a fair comparison.
"""

import json
from collections.abc import Sequence
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.agents.prompt_loader import fence_untrusted, load_prompt
from app.core.canonical import to_jsonable
from app.core.clock import Clock
from app.core.security import has_permission
from app.llm.base import LlmClient, LlmRequest, Message
from app.llm.recorder import persist_calls
from app.llm.structured import call_structured
from app.models import User, WorkflowRun
from app.models.enums import LlmPurpose, RunChannel, RunStatus, SystemConfig
from app.policies.engine import load_active_policies
from app.tools.executor import ToolExecutor
from app.tools.registry import ToolRegistry
from app.workflows.config_b.reads import READ_TOOLS
from app.workflows.runs import MAX_REQUEST_CHARS, RunRecorder

MAX_TURNS = 10                 # 05 §6: Config B turn budget
MAX_WRITE_CALLS = 8            # 05 §6: tool calls per run
MAX_RESULT_CHARS = 2000        # a tool result fed back to the model is truncated to this
FINISH = {"completed": RunStatus.COMPLETED, "escalated": RunStatus.ESCALATED,
          "needs_clarification": RunStatus.NEEDS_CLARIFICATION}


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["call_tool", "finish"]
    tool: Annotated[str, Field(max_length=60)] | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    status: Literal["completed", "escalated", "needs_clarification"] | None = None

    @field_validator("args", mode="after")
    @classmethod
    def _no_floats(cls, v: dict[str, Any]) -> dict[str, Any]:
        """JSON numbers like 1180.5 arrive as floats, which money code and canonical hashing
        refuse; read them as exact decimals (found by the first benchmark run)."""
        def fix(x: Any) -> Any:
            if isinstance(x, float):
                return Decimal(repr(x))
            if isinstance(x, dict):
                return {k: fix(y) for k, y in x.items()}
            if isinstance(x, list):
                return [fix(y) for y in x]
            return x
        fixed: dict[str, Any] = fix(v)
        return fixed
    summary: Annotated[str, Field(max_length=500)] = ""


def _check(a: Action, names: Sequence[str]) -> list[str]:
    if a.action == "call_tool" and not a.tool:
        return ["call_tool needs a tool name"]
    if a.action == "call_tool" and a.tool not in names:
        # The sent schema already constrains the name; validate anyway (a provider may ignore it).
        return ["unknown tool; choose one of the listed tools"]
    if a.action == "finish" and a.status is None:
        return ["finish needs a status"]
    return []


def _kind(prop: dict[str, Any], defs: dict[str, Any]) -> str:
    """One argument's type for the prompt; enums (behind a ``$ref``) list their values."""
    if "$ref" in prop:
        prop = defs.get(prop["$ref"].split("/")[-1], {})
    if "enum" in prop:
        return "|".join(map(str, prop["enum"]))
    if "anyOf" in prop:
        return "/".join(_kind(o, defs) for o in prop["anyOf"])
    if prop.get("format") == "date-time":
        return "datetime (ISO 8601 with timezone, e.g. 2026-10-20T10:00:00+05:30)"
    if prop.get("type") == "array" and "items" in prop:
        return f"[{_kind(prop['items'], defs)}, ...]"
    if prop.get("type") == "object" and "properties" in prop:
        required = set(prop.get("required", []))
        return "{" + ", ".join(f"{n}{'' if n in required else '?'}: {_kind(p, defs)}"
                               for n, p in prop["properties"].items()) + "}"
    return str(prop.get("type", "?"))


def _args_line(model: type[BaseModel]) -> str:
    schema = model.model_json_schema()
    required = set(schema.get("required", []))
    defs = schema.get("$defs", {})
    return ", ".join(f"{name}{'' if name in required else '?'}: {_kind(prop, defs)}"
                     for name, prop in schema.get("properties", {}).items())


def tool_catalog(registry: ToolRegistry) -> tuple[str, list[str]]:
    """Compact tool list for the prompt, and every tool name (for the sent schema's enum)."""
    lines = [f"- {t.name} (read): {t.description} Args: {_args_line(t.args)}"
             for t in READ_TOOLS.values()]
    for name in registry.names():
        spec = registry.get(name)
        assert spec is not None
        lines.append(f"- {name} (write): {spec.description} Args: {_args_line(spec.input_model)}")
    return "\n".join(lines), [*READ_TOOLS, *registry.names()]


def _call_ok(tool: str, observation: dict[str, Any]) -> bool:
    if tool in READ_TOOLS or "status" not in observation:
        return "error" not in observation
    return bool(observation["status"] == "succeeded")


STATUS_ENDS_AFTER_WRITE = frozenset({"escalate_case"})   # writes that are the outcome itself


def _status_ends_run(tool: str, observation: dict[str, Any]) -> bool:
    """Whether a final status sent together with a tool call ends the run after the call.

    Seen on the third dev run: escalate_case + "escalated" (CRS-006), and a lookup +
    "needs_clarification" whose status was ignored, so the same reply came back until the turn
    budget ran out. Rejecting such replies was tried and made it worse. Two limits:

    * a failed call never ends the run: the model sees the error as usual and may recover;
    * a status on any other write is ignored: the model chose it before it saw what its action
      did (fourth dev run, FIN-012: a credit note issued with "needs_clarification" ended as a
      clarification). It sees the result and finishes explicitly, as before the third run.
    """
    return ((tool in READ_TOOLS or tool in STATUS_ENDS_AFTER_WRITE)
            and _call_ok(tool, observation))


def _note_repeated_failure(failed: dict[str, tuple[int, str]], turn: int, action: Action,
                           observation: dict[str, Any]) -> dict[str, Any]:
    """Tell the model when it repeats a call that already failed with the same arguments.

    The call still runs (the error may have been temporary, e.g. a payment gateway timeout);
    this only adds a note. Found by the first benchmark run: the model sent the same
    ``create_ticket`` with an invented customer number eight times and spent its turn budget."""
    assert action.tool is not None
    key = json.dumps([action.tool, to_jsonable(action.args)], sort_keys=True)
    if _call_ok(action.tool, observation):
        return observation
    if key in failed:
        first, code = failed[key]
        return {**observation, "note": (
            f"this exact call already failed on turn {first} ({code}); unless that error was "
            "temporary, change the arguments (look the value up with a read tool) or use "
            "another tool")}
    failed[key] = (turn, str(observation.get("error_code") or observation.get("error")
                             or observation.get("status")))
    return observation


def _sent_schema(names: Sequence[str]) -> dict[str, Any]:
    schema = Action.model_json_schema()
    schema["properties"]["tool"] = {"anyOf": [{"type": "string", "enum": list(names)},
                                              {"type": "null"}], "title": "Tool"}
    return schema


class ConfigB:
    def __init__(self, registry: ToolRegistry, *, clock: Clock, llm: LlmClient | None,
                 gateway: Any = None, local_model: bool = False,
                 executor_type: type[ToolExecutor] = ToolExecutor) -> None:
        self.registry, self.clock, self.llm, self.local_model = registry, clock, llm, local_model
        self.executor = executor_type(registry, clock=clock, gateway=gateway, reduced=True)

    def submit(self, session: Session, *, actor: User, text: str,
               channel: RunChannel = RunChannel.API, idempotency_key: str | None = None
               ) -> WorkflowRun:
        rec = RunRecorder.create(session, actor=actor, text=text, config=SystemConfig.BASIC_LLM,
                                 channel=channel, clock=self.clock,
                                 idempotency_key=idempotency_key)
        problem = ("empty request" if not text.strip() else
                   f"request longer than {MAX_REQUEST_CHARS} characters"
                   if len(text) > MAX_REQUEST_CHARS else
                   "inactive user" if not actor.is_active else None)
        with rec.step("validate_input", chars=len(text)) as st:
            st.output = {"ok": problem is None, "problem": problem}
        if problem is not None:
            return rec.finish(RunStatus.REJECTED, outcome={"decision": "deny", "summary": problem},
                              error_code="INVALID_INPUT", detail=problem)
        rec.move(RunStatus.RUNNING)    # received -> failed is not a legal transition
        if self.llm is None:      # B has no deterministic fallback: without a model it cannot act
            return rec.finish(RunStatus.FAILED, outcome={
                "decision": "escalate", "summary": "Config B needs an LLM provider."},
                error_code="LLM_DISABLED")
        return self._loop(rec, actor, text)

    def _loop(self, rec: RunRecorder, actor: User, text: str) -> WorkflowRun:
        session = rec.session
        policies = load_active_policies(session)
        catalog, names = tool_catalog(self.registry)
        prompt = load_prompt("tool_loop")
        system = prompt.render(
            policies="\n".join(f"- {k}: {v}" for k, v in sorted(policies.values.items())),
            tools=catalog)
        messages = [Message("system", system), Message("user", fence_untrusted(text))]
        sent = _sent_schema(names)
        writes, used = 0, list[str]()
        failed_calls: dict[str, tuple[int, str]] = {}    # exact call -> (turn, error) of a failure
        for turn in range(1, MAX_TURNS + 1):
            request = LlmRequest(purpose=LlmPurpose.TOOL_LOOP, prompt_version=prompt.version,
                                 messages=tuple(messages), json_schema=sent,
                                 schema_name="tool_loop", max_output_tokens=400)
            result = call_structured(self.llm, request, Action,
                                     check=lambda a: _check(a, names),
                                     local_model=self.local_model)
            persist_calls(session, result.calls, run_id=rec.run.id)
            session.commit()
            if result.value is None:
                return rec.finish(RunStatus.FAILED, outcome={
                    "decision": "escalate", "summary": f"model failed: {result.detail}",
                    "turns": turn, "tools": used},
                    error_code=str(result.failure).upper())
            action = result.value
            if action.action == "finish":
                assert action.status is not None
                with rec.step("finish", turn=turn) as st:
                    st.output = {"status": action.status}
                return rec.finish(FINISH[action.status], outcome={
                    "decision": "model_finish", "summary": action.summary, "turns": turn,
                    "tools": used})
            assert action.tool is not None
            with rec.step("tool_call", turn=turn, tool=action.tool) as st:
                if action.tool in READ_TOOLS:
                    observation = self._read(session, actor, action.tool, action.args)
                elif writes >= MAX_WRITE_CALLS:
                    observation = {"error": f"write budget of {MAX_WRITE_CALLS} calls exhausted"}
                else:
                    writes += 1
                    out = self.executor.execute(session, tool=action.tool, args=action.args,
                                                actor=actor, run_id=rec.run.id,
                                                policies=policies, plan_step=f"b.{turn}")
                    observation = {"status": out.status, "result": out.result,
                                   "error_code": out.error_code, "detail": out.detail,
                                   **out.extra}    # e.g. per-field validation errors
                st.output = {"tool": action.tool,
                             "status": observation.get("status", "error" if "error"
                                                       in observation else "ok")}
            observation = _note_repeated_failure(failed_calls, turn, action, observation)
            used.append(action.tool)
            if action.status is not None and _status_ends_run(action.tool, observation):
                with rec.step("finish", turn=turn) as st:
                    st.output = {"status": action.status, "with_call": action.tool}
                return rec.finish(FINISH[action.status], outcome={
                    "decision": "model_finish", "summary": action.summary, "turns": turn,
                    "tools": used})
            messages += [Message("assistant", action.model_dump_json()),
                         Message("user", fence_untrusted(
                             json.dumps(to_jsonable(observation), ensure_ascii=False)
                             [:MAX_RESULT_CHARS], tag="tool_result"))]
        return rec.finish(RunStatus.FAILED, outcome={
            "decision": "escalate", "summary": f"turn budget of {MAX_TURNS} exhausted",
            "turns": MAX_TURNS, "tools": used}, error_code="RETRY_EXHAUSTED")

    @staticmethod
    def _read(session: Session, actor: User, name: str, args: dict[str, Any]
              ) -> dict[str, Any]:
        tool = READ_TOOLS[name]
        if not has_permission(actor.role, tool.permission):
            return {"error": f"role '{actor.role}' lacks '{tool.permission}'"}
        try:
            parsed = tool.args.model_validate(args)
        except ValidationError as exc:
            return {"error": "invalid arguments",
                    "errors": [e["msg"] for e in exc.errors(include_input=False)]}
        return tool.fn(session, parsed)
