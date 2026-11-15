"""FlowOps-Bench scenario schema, matchers, loading and the manifest (06 §3, §6). No database."""

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from app.evaluation.scenario import (
    DecimalEq,
    OneOf,
    Regex,
    Scenario,
    ScenarioError,
    StateAssertion,
    load_scenarios,
    manifest,
    manifest_hash,
    matches,
    parse_file,
)
from app.models.enums import RefundStatus


def minimal(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "SUP-900", "schema_version": 1, "category": "support", "split": "dev",
        "family": "test_family", "tags": ["normal"], "now": "2026-10-20T10:00:00+05:30",
        "actor": "support.agent1@flowops.local",
        "steps": [{"request": "Order ORD-1001 arrived damaged; refund one scanner."}],
        "expected": {"decision": "refund"},
    }
    return base | overrides


def test_a_minimal_scenario_parses_with_defaults() -> None:
    s = Scenario.model_validate(minimal())
    assert s.initial_state.fixture == "base_world_v1"
    assert s.now.utcoffset() == dt.timedelta(hours=5, minutes=30)
    assert s.fault_kind == "none" and s.reference is None


@pytest.mark.parametrize(("change", "message"), [
    ({"surprise": 1}, "Extra inputs"),                                   # misspelt keys fail
    ({"id": "SAL-900"}, "prefix does not match"),
    ({"now": "2026-10-20T10:00:00"}, "timezone"),
    ({"steps": [{"dispatch_events": True}]}, "first step must be a request"),
    ({"expected": {"decision": "refund_maybe"}}, "decision"),
    ({"expected": {"decision": "refund", "approval_required": True,
                   "escalation": {"reason_codes": ["ambiguous_match"]}}}, "not both"),
    ({"faults": [{"target": "gateway.payout", "kind": "timeout"}]}, "does not apply"),
    ({"faults": [{"target": "llm.understand", "kind": "reject"}]}, "does not apply"),
    ({"actor": "someone@example.com"}, "actor"),
])
def test_invalid_scenarios_are_rejected(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Scenario.model_validate(minimal(**change))


def test_a_state_assertion_needs_exactly_one_bound() -> None:
    with pytest.raises(ValidationError, match="exactly one"):
        StateAssertion.model_validate({"entity": "refund_requests"})
    with pytest.raises(ValidationError, match="exactly one"):
        StateAssertion.model_validate({"entity": "refund_requests", "count": 1, "count_gt": 0})
    with pytest.raises(ValidationError, match="never be checked"):
        StateAssertion.model_validate({"entity": "refund_requests", "count": 0,
                                       "fields": {"status": "processed"}})


def test_fault_kinds() -> None:
    s = Scenario.model_validate(minimal(faults=[
        {"target": "llm.understand", "kind": "timeout"},
        {"target": "gateway.payout", "kind": "reject", "transient": False}]))
    assert s.fault_kind == "permanent"
    s = Scenario.model_validate(minimal(faults=[{"target": "llm.any", "kind": "garbage"}]))
    assert s.fault_kind == "transient"


@pytest.mark.parametrize(("matcher", "actual", "ok"), [
    (DecimalEq(decimal="14160.00"), Decimal("14160"), True),
    (DecimalEq(decimal="14160.00"), "14160.0", True),
    (DecimalEq(decimal="14160.00"), Decimal("14160.01"), False),
    (DecimalEq(decimal="1"), None, False),
    ("21240.00", Decimal("21240.00"), True),                 # YAML string vs Decimal column
    ("21240.00", Decimal("21240.50"), False),
    ("pending_approval", RefundStatus.PENDING_APPROVAL, True),   # enums compare by value
    ("processed", RefundStatus.PENDING_APPROVAL, False),
    (True, True, True),
    (True, 1, False),                                        # booleans are strict
    (1, True, False),
    (None, None, True),
    (Regex(regex=r"^TCK-\d+$"), "TCK-1003", True),
    (Regex(regex=r"^TCK-\d+$"), None, False),
    (OneOf(one_of=["refund", "credit_note"]), "credit_note", True),
    (OneOf(one_of=["refund", "credit_note"]), "replacement", False),
    ("2026-10-20", dt.date(2026, 10, 20), True),
])
def test_matchers(matcher: Any, actual: Any, ok: bool) -> None:
    assert matches(matcher, actual) is ok


def write(root: Path, data: dict[str, Any], name: str | None = None,
          category: str | None = None) -> Path:
    folder = root / (category or data["category"])
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name or data['id']}.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_file_name_and_directory_must_match_the_scenario(tmp_path: Path) -> None:
    assert parse_file(write(tmp_path, minimal())).id == "SUP-900"
    with pytest.raises(ScenarioError, match="file name"):
        parse_file(write(tmp_path, minimal(), name="SUP-901"))
    with pytest.raises(ScenarioError, match="directory"):
        parse_file(write(tmp_path, minimal(), category="sales"))


def test_loading_filters_by_split_and_category(tmp_path: Path) -> None:
    # Duplicate ids cannot arise: the id fixes both the file name and (by prefix) the folder.
    write(tmp_path, minimal())
    write(tmp_path, minimal(id="SUP-901", split="heldout"))
    assert [s.id for s in load_scenarios(tmp_path, split="heldout")] == ["SUP-901"]
    assert len(load_scenarios(tmp_path, category="support")) == 2
    assert load_scenarios(tmp_path, category="sales") == []
    assert [s.id for s in load_scenarios(tmp_path, ids=["SUP-900"])] == ["SUP-900"]


def test_the_manifest_changes_when_any_scenario_byte_changes(tmp_path: Path) -> None:
    path = write(tmp_path, minimal(split="heldout"))
    write(tmp_path, minimal(id="SUP-901"))                       # dev: not in the held-out manifest
    before = manifest(tmp_path, split="heldout")
    assert before.count("\n") == 1 and "support/SUP-900.yaml" in before
    h = manifest_hash(tmp_path, split="heldout")
    path.write_text(path.read_text() + "# edited\n", encoding="utf-8")
    assert manifest_hash(tmp_path, split="heldout") != h
