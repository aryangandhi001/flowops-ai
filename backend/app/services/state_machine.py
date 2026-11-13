"""Explicit state machines: one transition table per entity.

A database CHECK constraint can validate a status *value* but not a *move*: ``processed →
requested`` writes a perfectly legal value. Allowed moves therefore live here, in one table per
entity, and every status change in the services goes through :meth:`StateMachine.apply`.
The tables are the code form of the diagrams in ``docs/architecture/03-state-machines.md``; a
test parses those diagrams and fails if the two disagree.
"""

from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Any

from app.core.errors import InvalidStateTransitionError


class StateMachine[S: StrEnum]:
    def __init__(self, entity: str, states: type[S], initial: Iterable[S],
                 transitions: Mapping[S, Iterable[S]]) -> None:
        self.entity = entity
        self.states = states
        self.initial: frozenset[S] = frozenset(initial)
        self._edges: dict[S, frozenset[S]] = {s: frozenset(transitions.get(s, ())) for s in states}
        unknown = set(transitions) - set(states)
        if unknown:
            raise ValueError(f"{entity}: transitions from unknown states {sorted(unknown)}")
        for source, targets in self._edges.items():
            if source in targets:
                raise ValueError(f"{entity}: self-transition {source} is not allowed")
        unreachable = set(states) - self.reachable()
        if unreachable:
            raise ValueError(f"{entity}: unreachable states {sorted(unreachable)}")

    def targets(self, source: S) -> frozenset[S]:
        return self._edges[source]

    def can(self, source: S, target: S) -> bool:
        return target in self._edges[source]

    @property
    def terminal(self) -> frozenset[S]:
        return frozenset(s for s, targets in self._edges.items() if not targets)

    @property
    def edges(self) -> frozenset[tuple[S, S]]:
        return frozenset((s, t) for s, targets in self._edges.items() for t in targets)

    def reachable(self) -> set[S]:
        seen, frontier = set(self.initial), list(self.initial)
        while frontier:
            for target in self._edges[frontier.pop()]:
                if target not in seen:
                    seen.add(target)
                    frontier.append(target)
        return seen

    def check(self, source: S, target: S) -> None:
        if not self.can(source, target):
            raise InvalidStateTransitionError(
                f"{self.entity} cannot move from '{source}' to '{target}'",
                extra={"entity": self.entity, "from": str(source), "to": str(target)})

    def apply(self, obj: Any, target: S, *, attr: str = "status") -> None:
        """Validate and perform ``obj.<attr> = target``. The row's version column (optimistic
        locking) makes a concurrent writer fail with ``StaleDataError`` at flush."""
        self.check(getattr(obj, attr), target)
        setattr(obj, attr, target)
