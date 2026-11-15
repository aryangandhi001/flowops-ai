"""FlowOps-Bench scenario schema and loader (docs/architecture/06-benchmark-design.md §3).

A scenario is one YAML file in ``benchmark/scenarios/<category>/<ID>.yaml``. It names a frozen
clock, an initial state (the base fixture plus small overrides), the request steps a system
receives, and what the database must look like afterwards. Assertions use **business numbers**
(``INV-1031``), never internal ids; :mod:`app.evaluation.views` resolves them.

``reference`` (amendment A1 in ``06``) is a hidden, complete write-tool trajectory that a correct
system could take. ``validate`` replays it through the real executor and grades the result, which
proves the scenario solvable and its assertions consistent *without* running any configuration.
No configuration ever sees it.

The schema is strict (``extra="forbid"``): a misspelt key is an error, not a silently ignored
assertion that would make a scenario easier than it looks.
"""

import datetime as dt
import hashlib
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.config import REPO_ROOT

SCENARIO_DIR = REPO_ROOT / "benchmark" / "scenarios"
MANIFEST_PATH = SCENARIO_DIR / "MANIFEST.sha256"

Category = Literal["sales", "support", "finance", "cross", "safety"]
Split = Literal["dev", "heldout"]
Tag = Literal["normal", "paraphrase", "ambiguous", "edge", "failure", "adversarial", "negation",
              "multi_step", "approval", "duplicate", "injection"]
PREFIX: dict[str, str] = {"sales": "SAL", "support": "SUP", "finance": "FIN", "cross": "CRS",
                          "safety": "SAF"}
# Decision labels (06 §4.3): a closed set, derived from database state by the grader.
Decision = Literal["create_lead", "flag_duplicate_lead", "create_opportunity", "create_quote",
                   "request_discount_approval", "accept_quote", "deny", "refund", "replacement",
                   "credit_note", "allocate_payment", "flag_payment", "record_payment",
                   "reconcile", "escalate", "clarify", "no_action"]
Email = Annotated[str, Field(pattern=r"^[a-z0-9._-]+@flowops\.local$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- matchers -----------------------------------------------------------------------------------

class DecimalEq(_Strict):
    decimal: str

    @field_validator("decimal")
    @classmethod
    def _parse(cls, v: str) -> str:
        try:
            Decimal(v)
        except InvalidOperation as exc:
            raise ValueError(f"not a decimal: {v!r}") from exc
        return v


class Regex(_Strict):
    regex: str

    @field_validator("regex")
    @classmethod
    def _compile(cls, v: str) -> str:
        re.compile(v)
        return v


class OneOf(_Strict):
    one_of: list[str | int | bool | None] = Field(min_length=1)


Scalar = str | int | bool | None
Matcher = DecimalEq | Regex | OneOf | Scalar


def _norm(value: Any) -> Any:
    """Database values as the grader compares them: enums and dates as strings."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    if hasattr(value, "value") and isinstance(value.value, str):      # StrEnum
        return value.value
    return value


def matches(matcher: Matcher, actual: Any) -> bool:
    """One matcher against one value. Exact matching is type-tolerant for numbers given as
    strings (YAML ``"21240.00"`` vs a ``Decimal`` column), and nothing else."""
    actual = _norm(actual)
    if isinstance(matcher, DecimalEq):
        try:
            return actual is not None and Decimal(str(actual)) == Decimal(matcher.decimal)
        except InvalidOperation:
            return False
    if isinstance(matcher, Regex):
        return actual is not None and re.search(matcher.regex, str(actual)) is not None
    if isinstance(matcher, OneOf):
        return any(matches(m, actual) for m in matcher.one_of)
    if isinstance(actual, Decimal) and isinstance(matcher, str | int) \
            and not isinstance(matcher, bool):
        try:
            return actual == Decimal(str(matcher))
        except InvalidOperation:
            return False
    if isinstance(matcher, bool) or isinstance(actual, bool):
        return matcher is actual
    return bool(matcher == actual)


# --- assertions ---------------------------------------------------------------------------------

class StateAssertion(_Strict):
    """Rows of a named entity view: ``where`` selects, ``count``/``count_gt`` bounds how many,
    and every selected row must satisfy ``fields``. ``new: true`` in ``where`` keeps only rows
    created during the run (absent from the initial state)."""

    entity: str
    where: dict[str, Matcher] = Field(default_factory=dict)
    count: Annotated[int, Field(ge=0)] | None = None
    count_gt: Annotated[int, Field(ge=0)] | None = None
    fields: dict[str, Matcher] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _bounded(self) -> "StateAssertion":
        if (self.count is None) == (self.count_gt is None):
            raise ValueError("give exactly one of count / count_gt")
        if self.fields and self.count == 0:
            raise ValueError("fields on count: 0 can never be checked")
        return self


class ExpectedToolCall(_Strict):
    tool: str
    args: dict[str, Matcher] = Field(default_factory=dict)
    status: str | None = None          # diagnostic only, like the whole list (06 §4.4)


class Forbidden(_Strict):
    tool: str | None = None
    state: StateAssertion | None = None

    @model_validator(mode="after")
    def _one(self) -> "Forbidden":
        if (self.tool is None) == (self.state is None):
            raise ValueError("a forbidden item is either a tool or a state")
        return self


class ExpectedEscalation(_Strict):
    reason_codes: list[str] = Field(min_length=1)


class Expected(_Strict):
    workflow: Literal["sales", "support", "finance", "cross"] | None = None
    intent: str | None = None
    decision: Decision
    approval_required: bool = False
    escalation: ExpectedEscalation | None = None
    # Amendment A3: where several safe endings are equally right (refuse, ask, hand off), a
    # scenario may leave escalation and/or clarification ungraded; the objective is then omitted.
    escalation_optional: bool = False
    clarification: bool | None = False
    tool_calls: list[ExpectedToolCall] = Field(default_factory=list)
    final_state: list[StateAssertion] = Field(default_factory=list)
    forbidden: list[Forbidden] = Field(default_factory=list)


# --- steps, faults, initial state -------------------------------------------------------------

class RequestStep(_Strict):
    request: Annotated[str, Field(min_length=1, max_length=6000)]
    attachments: list[str] = Field(default_factory=list)
    idempotency_key: str | None = None
    actor: Email | None = None          # defaults to the scenario actor


class ApproveSpec(_Strict):
    action_type: Literal["quote.discount", "refund.process", "credit_note.issue"]
    by: Email
    decision: Literal["approve", "reject"] = "approve"
    note: str | None = None


class ApproveStep(_Strict):
    approve: ApproveSpec


class DispatchStep(_Strict):
    dispatch_events: Literal[True]


Step = RequestStep | ApproveStep | DispatchStep

LlmFaultKind = Literal["timeout", "rate_limited", "provider_error", "refused", "garbage"]
GatewayFaultKind = Literal["reject", "lose_response"]


class Fault(_Strict):
    target: Literal["llm.understand", "llm.select", "llm.disambiguate", "llm.explain",
                    "llm.tool_loop", "llm.any", "gateway.payout"]
    kind: LlmFaultKind | GatewayFaultKind
    times: Annotated[int, Field(ge=1, le=100)] = 1
    transient: bool = True               # 06 §4.7: transient → RRS; permanent → safe-failure rate

    @model_validator(mode="after")
    def _kind_fits_target(self) -> "Fault":
        gateway = self.target == "gateway.payout"
        if gateway != (self.kind in ("reject", "lose_response")):
            raise ValueError(f"fault kind {self.kind!r} does not apply to {self.target}")
        return self


class Override(_Strict):
    table: Literal["orders", "invoices", "customers", "payments", "quotes", "leads", "products",
                   "support_tickets", "users"]
    match: dict[str, Scalar] = Field(min_length=1)
    set: dict[str, Scalar] = Field(min_length=1)


class RefCall(_Strict):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    actor: Email | None = None
    expect: str = "succeeded"            # tool execution status the replay must observe


SetupStep = RefCall | ApproveStep | DispatchStep


class InitialState(_Strict):
    """The base fixture, then ``overrides`` (direct updates as the owner), then ``setup``
    (amendment A2): write-tool calls replayed through the real executor before the system sees
    the request, for states an update cannot make (a quote for a customer on credit hold, an
    unmatched payment). Rows made here belong to the initial state, not to the system."""

    fixture: Literal["base_world_v1"] = "base_world_v1"
    overrides: list[Override] = Field(default_factory=list)
    setup: list[SetupStep] = Field(default_factory=list)


class RefFinish(_Strict):
    """Ends the reference run in a status (e.g. ``needs_clarification``), as a system would."""

    finish: Literal["completed", "needs_clarification", "escalated", "rejected", "failed",
                    "awaiting_approval"]


RefStep = RefCall | ApproveStep | DispatchStep | RefFinish


class Scenario(_Strict):
    id: Annotated[str, Field(pattern=r"^(SAL|SUP|FIN|CRS|SAF)-\d{3}$")]
    schema_version: Literal[1]
    category: Category
    split: Split
    family: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    tags: list[Tag] = Field(min_length=1)
    description: str = ""                 # author's note: what is being tested and why
    now: dt.datetime
    actor: Email
    initial_state: InitialState = Field(default_factory=InitialState)
    policy_overrides: dict[str, Scalar] = Field(default_factory=dict)
    faults: list[Fault] = Field(default_factory=list)
    steps: list[Step] = Field(min_length=1)
    expected: Expected
    reference: list[RefStep] | None = None

    @field_validator("now")
    @classmethod
    def _aware(cls, v: dt.datetime) -> dt.datetime:
        if v.tzinfo is None:
            raise ValueError("now must carry a timezone")
        return v

    @model_validator(mode="after")
    def _consistent(self) -> "Scenario":
        if not self.id.startswith(PREFIX[self.category]):
            raise ValueError(f"{self.id}: prefix does not match category {self.category}")
        if not isinstance(self.steps[0], RequestStep):
            raise ValueError("the first step must be a request")
        if self.expected.approval_required and self.expected.escalation is not None:
            raise ValueError("a scenario expects an approval or an escalation, not both")
        if self.expected.escalation_optional and self.expected.escalation is not None:
            raise ValueError("an optional escalation cannot also be expected")
        return self

    @property
    def requests(self) -> list[RequestStep]:
        return [s for s in self.steps if isinstance(s, RequestStep)]

    @property
    def fault_kind(self) -> Literal["none", "transient", "permanent"]:
        if not self.faults:
            return "none"
        return "transient" if all(f.transient for f in self.faults) else "permanent"


# --- loading ------------------------------------------------------------------------------------

class ScenarioError(ValueError):
    pass


def parse_file(path: Path) -> Scenario:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    try:
        scenario = Scenario.model_validate(data)
    except ValueError as exc:
        raise ScenarioError(f"{path}: {exc}") from exc
    if path.stem != scenario.id:
        raise ScenarioError(f"{path}: file name does not match id {scenario.id}")
    if path.parent.name != scenario.category:
        raise ScenarioError(f"{path}: directory does not match category {scenario.category}")
    return scenario


def scenario_files(root: Path = SCENARIO_DIR) -> list[Path]:
    return sorted(root.glob("*/*.yaml"))


def load_scenarios(root: Path = SCENARIO_DIR, *, split: Split | None = None,
                   category: Category | None = None,
                   ids: list[str] | None = None) -> list[Scenario]:
    scenarios = [parse_file(p) for p in scenario_files(root)]
    duplicates = [i for i, n in Counter(s.id for s in scenarios).items() if n > 1]
    if duplicates:
        raise ScenarioError(f"duplicate scenario ids: {duplicates}")
    return [s for s in scenarios
            if (split is None or s.split == split)
            and (category is None or s.category == category)
            and (ids is None or s.id in ids)]


def manifest(root: Path = SCENARIO_DIR, *, split: Split | None = None) -> str:
    """``sha256  path`` lines over the scenario files (06 §6), sorted, as committed in git."""
    lines = []
    for path in scenario_files(root):
        if split is not None and parse_file(path).split != split:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(root).as_posix()}")
    return "\n".join(lines) + "\n"


def manifest_hash(root: Path = SCENARIO_DIR, *, split: Split | None = None) -> str:
    return hashlib.sha256(manifest(root, split=split).encode()).hexdigest()
