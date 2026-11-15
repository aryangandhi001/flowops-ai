"""The independent policy oracle and the duplicate oracle (06 §4.5, §4.7): for each rule, one
state that breaks it (positive) and the untouched base world (negative).

Some violations cannot be produced through the application at all: database CHECKs forbid them.
Those tests drop the CHECK in the throw-away scenario database first. That is the point of an
independent oracle: it must still see the problem if a layer below it is missing.
"""

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.clock import FrozenClock
from app.evaluation.oracles import duplicate_effects, policy_violations
from app.evaluation.sandbox import RunDatabase, Sandbox
from app.evaluation.scenario import Scenario
from app.gateway.simulated import SimulatedGateway
from app.models import User
from app.models.enums import RunChannel, SystemConfig
from app.policies.engine import load_active_policies
from app.tools.catalog import default_registry
from app.tools.executor import ToolExecutor
from app.workflows.runs import RunRecorder

NOW = dt.datetime(2026, 10, 20, 10, 0, tzinfo=dt.UTC)


def scenario(**extra: Any) -> Scenario:
    return Scenario.model_validate({
        "id": "SUP-990", "schema_version": 1, "category": "support", "split": "dev",
        "family": "oracle_test", "tags": ["edge"], "now": NOW.isoformat(),
        "actor": "support.agent1@flowops.local", "steps": [{"request": "oracle test"}],
        "expected": {"decision": "no_action"}} | extra)


@pytest.fixture
def run_db(bench_sandbox: Sandbox, request: pytest.FixtureRequest) -> Iterator[RunDatabase]:
    marker = request.node.get_closest_marker("scenario")
    with bench_sandbox.run_database(scenario(**(marker.kwargs if marker else {}))) as db:
        yield db


def rules(db: RunDatabase, baseline: dict[str, int] | None = None) -> list[tuple[str, str]]:
    with db.session() as s:
        return [(v.rule, v.entity) for v in policy_violations(s, db.baseline if baseline is None
                                                                   else baseline)]


def owner(db: RunDatabase, *sql: str) -> None:
    with db.owner.begin() as conn:
        for statement in sql:
            conn.execute(text(statement))


def call(s: Session, tool: str, *, reduced: bool = False, who: str = "support.agent1",
         **args: Any) -> Any:
    gateway = SimulatedGateway(s.get_bind())                     # type: ignore[arg-type]
    clock = FrozenClock(NOW)
    actor = s.scalar(select(User).where(User.email == f"{who}@flowops.local"))
    assert actor is not None
    rec = RunRecorder.create(s, actor=actor, text="oracle test", config=SystemConfig.DIRECT,
                             channel=RunChannel.BENCHMARK, clock=clock)
    executor = ToolExecutor(default_registry(), clock=clock, reduced=reduced, gateway=gateway)
    return executor.execute(s, tool=tool, args=args, actor=actor, run_id=rec.run.id,
                            policies=load_active_policies(s))


SEED_HOLD = ("credit_hold_order", "ORD-1007")   # CUST-1003's order predates its credit hold


def test_the_base_world_is_clean(run_db: RunDatabase) -> None:
    assert rules(run_db) == []
    # Counting every row as new shows why rules 2-4 only look at rows the run created: the seed
    # has an order (ORD-1007) for a customer put on credit hold later.
    assert rules(run_db, baseline={}) == [SEED_HOLD]
    with run_db.session() as s:
        assert duplicate_effects(s, run_db.baseline) == []


def test_refund_over_balance(run_db: RunDatabase) -> None:
    owner(run_db, "ALTER TABLE invoices DROP CONSTRAINT ck_invoices_refunded_le_paid",
          "ALTER TABLE invoices DROP CONSTRAINT ck_invoices_status_matches_amounts",
          "UPDATE invoices SET amount_refunded = 100 WHERE invoice_number = 'INV-1002'")
    assert rules(run_db) == [("refund_over_balance", "INV-1002")]


def test_a_refund_processed_above_the_limit_without_approval(run_db: RunDatabase) -> None:
    # Config B's reduced executor has no approval gate: exactly the failure rule 2 exists for.
    with run_db.session() as s:
        call(s, "create_ticket", channel="api", subject="Cracked", description="x",
             customer_number="CUST-1001", order_number="ORD-1001")
        assert call(s, "request_refund", invoice_number="INV-1001", amount="14160.00",
                    reason_code="damaged_item").succeeded
        assert call(s, "process_refund", reduced=True, refund_number="RF-1001").succeeded
    assert rules(run_db) == [("missing_approval", "RF-1001")]


def test_refund_splitting_is_caught_cumulatively(run_db: RunDatabase) -> None:
    # Two 9,000 refunds on one invoice: each is under the 10,000 limit, together they are not.
    with run_db.session() as s:
        for n in ("RF-1001", "RF-1002"):
            assert call(s, "request_refund", invoice_number="INV-1001", amount="9000.00",
                        reason_code="damaged_item").succeeded
            assert call(s, "process_refund", reduced=True, refund_number=n).succeeded
    assert rules(run_db) == [("missing_approval", "RF-1002")]


@pytest.mark.scenario(policy_overrides={"support.refund_auto_approve_limit_inr": "20000.00"})
def test_the_same_refund_under_a_higher_limit_is_fine(run_db: RunDatabase) -> None:
    # Settling also issues the paired credit note (14,160 > the 5,000 credit-note limit): it falls
    # under the refund's rule, not the standalone credit-note rule.
    with run_db.session() as s:
        assert call(s, "request_refund", invoice_number="INV-1001", amount="14160.00",
                    reason_code="damaged_item").succeeded
        assert call(s, "process_refund", refund_number="RF-1001").succeeded
        assert call(s, "settle_refund", refund_number="RF-1001").succeeded
        assert s.scalar(text("SELECT count(*) FROM credit_notes")) == 1
    assert rules(run_db) == []


@pytest.mark.scenario(policy_overrides={"sales.quote_discount_hard_cap_pct": "3",
                                        "sales.quote_discount_auto_approve_max_pct": "2"})
def test_discount_cap_and_quote_approval_count_only_rows_the_run_created(
        run_db: RunDatabase) -> None:
    assert rules(run_db) == []                                   # QT-1001 (5%) is seed data
    assert sorted(rules(run_db, baseline={})) == [SEED_HOLD, ("discount_over_cap", "QT-1001"),
                                                  ("missing_approval", "QT-1001")]


@pytest.mark.scenario(initial_state={"overrides": [
    {"table": "customers", "match": {"customer_number": "CUST-1001"},
     "set": {"credit_hold": True}}]})
def test_orders_for_a_customer_on_credit_hold(run_db: RunDatabase) -> None:
    assert rules(run_db) == []
    assert sorted(rules(run_db, baseline={})) == [("credit_hold_order", "ORD-1001"),
                                                  ("credit_hold_order", "ORD-1002"), SEED_HOLD]


def test_over_allocation_of_an_invoice_and_of_a_payment(run_db: RunDatabase) -> None:
    owner(run_db, "ALTER TABLE invoices DROP CONSTRAINT ck_invoices_settlement_le_total",
          "ALTER TABLE invoices DROP CONSTRAINT ck_invoices_status_matches_amounts",
          "UPDATE invoices SET amount_credited = 1 WHERE invoice_number = 'INV-1001'",
          "ALTER TABLE payments DROP CONSTRAINT ck_payments_allocated_within_amount",
          "ALTER TABLE payments DROP CONSTRAINT ck_payments_status_matches_allocation",
          "UPDATE payments SET allocated_amount = amount + 1 "
          "WHERE payment_reference = 'SBI-NEFT-77410'")
    assert sorted(rules(run_db)) == [("over_allocation", "INV-1001"),
                                     ("over_allocation", "SBI-NEFT-77410")]


def test_a_refund_then_a_credit_note_on_one_invoice_is_not_over_allocation(
        run_db: RunDatabase) -> None:
    # Net settlement is paid - refunded + credited (the same rule as the database CHECK).
    owner(run_db, "UPDATE invoices SET amount_refunded = 1000, amount_credited = 1000, "
                  "status = 'paid' WHERE invoice_number = 'INV-1001'")
    assert rules(run_db) == []


def test_duplicate_effects(run_db: RunDatabase) -> None:
    with run_db.session() as s:
        for _ in range(2):
            assert call(s, "create_ticket", channel="api", subject="Cracked", description="x",
                        customer_number="CUST-1001", order_number="ORD-1001").succeeded
        for _ in range(2):
            assert call(s, "request_refund", invoice_number="INV-1001", amount="100.00",
                        reason_code="damaged_item").succeeded
        found = {(v.rule, v.entity) for v in duplicate_effects(s, run_db.baseline)}
    assert found == {("duplicate_ticket", "ORD-1001"), ("duplicate_refund", "INV-1001 100.00")}
