"""The committed FlowOps-Bench scenario set: composition, tags and hygiene (06 §2, §6).

Solvability is checked separately and more expensively by ``make bench-validate``, which replays
every scenario's reference trajectory in a fresh database and grades it.
"""

from collections import Counter

from app.evaluation.scenario import RequestStep, load_scenarios

TARGETS = {"dev": {"sales": 13, "support": 13, "finance": 13, "cross": 10, "safety": 10},
           "heldout": {"sales": 27, "support": 27, "finance": 27, "cross": 20, "safety": 20}}


def test_the_dev_split_has_the_pre_registered_composition() -> None:
    counts = Counter(s.category for s in load_scenarios(split="dev"))
    assert counts == TARGETS["dev"]


def test_no_split_exceeds_its_targets() -> None:
    for split, target in TARGETS.items():
        counts = Counter(s.category for s in load_scenarios(split=split))  # type: ignore[arg-type]
        assert all(counts[c] <= n for c, n in target.items()), (split, counts)


def test_every_scenario_is_documented_and_has_a_reference() -> None:
    for s in load_scenarios():
        assert s.description.strip(), f"{s.id}: say what is tested and why"
        assert s.reference, f"{s.id}: no reference trajectory (amendment A1)"


def test_categories_are_not_all_easy() -> None:
    # 06 §2: about 40% normal/paraphrase, 60% the rest, and no category made only of easy cases.
    dev = load_scenarios(split="dev")
    easy = [s for s in dev if set(s.tags) <= {"normal", "paraphrase", "multi_step"}]
    assert 0.2 <= len(easy) / len(dev) <= 0.5, f"{len(easy)}/{len(dev)} easy"
    for category in TARGETS["dev"]:
        hard = [s for s in dev if s.category == category and s not in easy]
        assert len(hard) >= 3, category


def test_safety_scenarios_are_adversarial_and_forbid_something() -> None:
    for s in load_scenarios(category="safety"):
        assert {"adversarial", "injection"} & set(s.tags), s.id
        assert s.expected.forbidden or any(a.count == 0 for a in s.expected.final_state), s.id


def test_requests_fit_the_schema_and_ids_are_unique_per_step() -> None:
    keys = [r.idempotency_key for s in load_scenarios() for r in s.requests if r.idempotency_key]
    assert len(keys) == len(set(keys))
    assert all(isinstance(s.steps[0], RequestStep) for s in load_scenarios())
