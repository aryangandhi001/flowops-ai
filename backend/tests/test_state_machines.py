"""State machines: code matches the design diagrams, and every (from, to) pair behaves as declared.

The diagrams in docs/architecture/03-state-machines.md are parsed, so the document and the
transition tables cannot drift apart silently (the same approach as test_rbac_parity.py).
"""

import re
from decimal import Decimal
from enum import StrEnum
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import REPO_ROOT
from app.core.errors import InvalidStateTransitionError
from app.models import Invoice
from app.models.enums import InvoiceStatus, LeadStatus
from app.services.execution.states import DOMAIN_EVENT, RUN
from app.services.finance.states import (
    CREDIT_NOTE,
    INVOICE_PAYMENT,
    INVOICE_RECONCILIATION,
    PAYMENT,
    REFUND,
    derive_invoice_status,
)
from app.services.governance.states import APPROVAL, ESCALATION
from app.services.sales.states import ENQUIRY, LEAD, OPPORTUNITY, ORDER, QUOTE
from app.services.state_machine import StateMachine
from app.services.support.states import TICKET

DOC = REPO_ROOT / "docs" / "architecture" / "03-state-machines.md"

# The stateDiagram blocks of 03-state-machines.md, in order of appearance.
DIAGRAM_ORDER: list[StateMachine[Any]] = [
    RUN, LEAD, ENQUIRY, OPPORTUNITY, QUOTE, ORDER, TICKET, INVOICE_PAYMENT, INVOICE_RECONCILIATION,
    PAYMENT, REFUND, APPROVAL, DOMAIN_EVENT,
]
ALL_MACHINES: list[StateMachine[Any]] = [*DIAGRAM_ORDER, CREDIT_NOTE, ESCALATION]

_BLOCK = re.compile(r"```mermaid\n(stateDiagram-v2\n.*?)```", re.DOTALL)
_EDGE = re.compile(r"^\s*(\[\*\]|\w+)\s*-->\s*(\[\*\]|\w+)", re.MULTILINE)


def _diagrams() -> list[tuple[set[str], set[tuple[str, str]]]]:
    parsed = []
    for block in _BLOCK.findall(DOC.read_text(encoding="utf-8")):
        initial, edges = set(), set()
        for source, target in _EDGE.findall(block):
            if source == "[*]":
                initial.add(target)
            elif target != "[*]":
                edges.add((source, target))
        parsed.append((initial, edges))
    return parsed


def test_every_state_diagram_is_mapped() -> None:
    assert len(_diagrams()) == len(DIAGRAM_ORDER)


@pytest.mark.parametrize("index", range(len(DIAGRAM_ORDER)),
                         ids=[m.entity for m in DIAGRAM_ORDER])
def test_code_matches_design_diagram(index: int) -> None:
    machine = DIAGRAM_ORDER[index]
    initial, edges = _diagrams()[index]
    assert {str(s) for s in machine.initial} == initial
    code_edges = {(str(s), str(t)) for s, t in machine.edges}
    assert code_edges == edges, (
        f"{machine.entity}: only in code {sorted(code_edges - edges)}, "
        f"only in doc {sorted(edges - code_edges)}")


def _all_pairs() -> list[tuple[StateMachine[Any], StrEnum, StrEnum]]:
    return [(m, s, t) for m in ALL_MACHINES for s in m.states for t in m.states]


@pytest.mark.parametrize(("machine", "source", "target"), _all_pairs(),
                         ids=lambda v: getattr(v, "entity", None) or str(v))
def test_every_pair_is_allowed_exactly_when_declared(
        machine: StateMachine[Any], source: StrEnum, target: StrEnum) -> None:
    class Row:
        status = source

    row = Row()
    if (source, target) in machine.edges:
        machine.apply(row, target)
        assert row.status == target
    else:
        with pytest.raises(InvalidStateTransitionError) as caught:
            machine.apply(row, target)
        assert row.status == source                       # unchanged on refusal
        assert caught.value.extra == {"entity": machine.entity, "from": str(source),
                                      "to": str(target)}


@pytest.mark.parametrize("machine", ALL_MACHINES, ids=lambda m: m.entity)
def test_terminal_states_have_no_exit_and_everything_is_reachable(
        machine: StateMachine[Any]) -> None:
    assert machine.reachable() == set(machine.states)
    if machine is not INVOICE_RECONCILIATION:   # a perpetual dimension: reviewed <-> reconciled
        assert machine.terminal, "every lifecycle must be able to end"
    for state in machine.terminal:
        assert not machine.targets(state)


def test_invalid_tables_are_refused_at_definition() -> None:
    with pytest.raises(ValueError, match="unreachable"):
        StateMachine("x", LeadStatus, initial=[LeadStatus.NEW],
                     transitions={LeadStatus.NEW: [LeadStatus.QUALIFIED]})
    with pytest.raises(ValueError, match="self-transition"):
        StateMachine("x", LeadStatus, initial=[LeadStatus.NEW], transitions={
            LeadStatus.NEW: [LeadStatus.NEW, LeadStatus.QUALIFIED, LeadStatus.DISQUALIFIED,
                             LeadStatus.CONVERTED]})


# --- invoice payment status is derived from amounts -------------------------------------------

D = Decimal


@pytest.mark.parametrize(("paid", "refunded", "credited", "expected"), [
    ("0", "0", "0", InvoiceStatus.ISSUED),
    ("400", "0", "0", InvoiceStatus.PARTIALLY_PAID),
    ("1000", "0", "0", InvoiceStatus.PAID),
    ("0", "0", "1000", InvoiceStatus.PAID),              # settled entirely by credit
    ("600", "0", "400", InvoiceStatus.PAID),             # payment + credit
    ("1000", "200", "200", InvoiceStatus.PAID),          # refund paired with a credit note
    ("1000", "200", "0", InvoiceStatus.PARTIALLY_PAID),  # refund without credit reopens a balance
    ("300", "300", "0", InvoiceStatus.ISSUED),           # everything paid was refunded
])
def test_derive_invoice_status(paid: str, refunded: str, credited: str,
                               expected: InvoiceStatus) -> None:
    assert derive_invoice_status(total=D("1000"), paid=D(paid), refunded=D(refunded),
                                 credited=D(credited)) == expected


def test_derive_invoice_status_refuses_oversettlement() -> None:
    with pytest.raises(ValueError, match="exceeds total"):
        derive_invoice_status(total=D("100"), paid=D("100"), refunded=D("0"), credited=D("1"))


def test_seeded_invoices_have_the_derived_status(db: Session) -> None:
    invoices = db.scalars(select(Invoice)).all()
    assert invoices
    for inv in invoices:
        assert inv.status == derive_invoice_status(
            total=inv.total_amount, paid=inv.amount_paid, refunded=inv.amount_refunded,
            credited=inv.amount_credited), inv.invoice_number
