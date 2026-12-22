"""Tool specifications and the registry (docs/architecture/01-architecture.md §7).

A *tool* is the only unit in which business state changes. Its spec states everything the
executor needs to guard it: the input schema, the permission, whether it is critical, how policy
is evaluated, which approval type can gate it, the domain handler, and the postconditions that
must hold before its transaction may commit.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel

from app.core.security import Permission
from app.models.enums import ApprovalActionType
from app.policies.engine import PolicyDecision

if TYPE_CHECKING:
    from app.tools.context import ToolContext


@dataclass(frozen=True)
class HandlerResult:
    """What a handler changed: the main entity, and a JSON-able summary stored with the
    execution, returned to the caller and written (redacted) into the audit row."""

    entity_type: str
    entity_id: int | str
    data: dict[str, Any]


@dataclass(frozen=True)
class ApprovalTarget:
    """The business record an approval request is about, and the amount if any."""

    entity_type: str
    entity_id: int
    amount: Any = None


Handler = Callable[["ToolContext", Any], HandlerResult]
PolicyCheck = Callable[["ToolContext", Any], PolicyDecision]
Postconditions = Callable[["ToolContext", Any, HandlerResult], list[str]]
ApprovalHook = Callable[["ToolContext", Any], None]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    permission: Permission
    handler: Handler
    entity_type: str
    side_effect: Literal["read", "write"] = "write"
    critical: bool = False
    policy: PolicyCheck | None = None
    approval_action: ApprovalActionType | None = None
    approval_target: Callable[["ToolContext", Any], ApprovalTarget] | None = None
    on_approval_requested: ApprovalHook | None = None
    postconditions: Postconditions | None = None
    # Arguments stored as "[REDACTED]" in tool_executions, for tools whose input is personal text
    # that has its own table (website enquiries). Hashes still cover the exact values.
    private_fields: frozenset[str] = frozenset()
    version: int = 1

    def __post_init__(self) -> None:
        gated = (self.approval_action, self.approval_target)
        if any(g is not None for g in gated) and not all(g is not None for g in gated):
            raise ValueError(f"{self.name}: approval_action and approval_target go together")
        if self.input_model.model_config.get("extra") != "forbid":
            raise ValueError(f"{self.name}: input model must set extra='forbid'")


@dataclass
class ToolRegistry:
    _tools: dict[str, ToolSpec] = field(default_factory=dict)

    def register(self, spec: ToolSpec) -> ToolSpec:
        if spec.name in self._tools:
            raise ValueError(f"tool {spec.name!r} is already registered")
        self._tools[spec.name] = spec
        return spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    @classmethod
    def of(cls, specs: Iterable[ToolSpec]) -> "ToolRegistry":
        registry = cls()
        for spec in specs:
            registry.register(spec)
        return registry
