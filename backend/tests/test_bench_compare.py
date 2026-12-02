"""The paired comparison of configurations (06 §7.6, §8 and "Comparison analysis").

Reports are synthetic JSON files with only the fields the comparison reads, so these tests need
no database and no model.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from app.evaluation.cli import main
from app.evaluation.compare import compare, load, markdown


def report(tmp: Path, config: str, k: int, outcomes: dict[str, list[bool]], *,
           split: str = "heldout", manifest: str = "m" * 64,
           declarations: tuple[str, ...] = (), budget: frozenset[str] = frozenset()) -> Path:
    """``budget``: scenarios whose runs used up their turn budget (``RETRY_EXHAUSTED``)."""
    runs: list[dict[str, Any]] = [
        {"scenario_id": s, "attempt": i + 1,
         "run_errors": ["failed:RETRY_EXHAUSTED"] if s in budget else [],
         "grade": {"success": ok, "violations": [], "uca": 0}}
        for s, results in outcomes.items() for i, ok in enumerate(results)]
    body = {"meta": {"config": config, "split": split, "k": k, "manifest_hash": manifest,
                     "git_sha": "abc1234", "git_dirty": False, "model": "m",
                     "heldout_declarations": list(declarations)},
            "runs": runs}
    path = tmp / f"{config}-{split}.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


A_OUT = {"S1": [True], "S2": [True], "S3": [False], "S4": [False]}
C_OUT = {"S1": [True] * 3, "S2": [True, False, True], "S3": [True] * 3, "S4": [False] * 3}


def test_mcnemar_counts_scenarios_that_passed_every_run(tmp_path: Path) -> None:
    cmp = compare([load(report(tmp_path, "C", 3, C_OUT)), load(report(tmp_path, "A", 1, A_OUT))])
    [pair] = cmp.pairs
    assert (pair.first, pair.second) == ("A", "C")             # sorted by name
    # every run passed: A = S1, S2; C = S1, S3 (S2 passed only 2 of 3)
    assert (pair.both, pair.mcnemar.b, pair.mcnemar.c, pair.neither) == (1, 1, 1, 1)
    assert pair.mcnemar.p_value == 1.0
    # effect size uses fractions: A - C = (0 + 1/3 - 1 + 0) / 4
    assert pair.diff[0] == pytest.approx(-1 / 6)
    assert pair.diff[1] <= pair.diff[0] <= pair.diff[2]
    assert cmp.beats_c == {"A": ["S2"]}                        # 1/1 > 2/3


def test_all_pairs_and_every_scenario_where_a_or_b_beats_c(tmp_path: Path) -> None:
    b_out = {"S1": [False] * 3, "S2": [True] * 3, "S3": [False] * 3, "S4": [True, False, False]}
    cmp = compare([load(report(tmp_path, n, k, o))
                   for n, k, o in (("A", 1, A_OUT), ("B", 3, b_out), ("C", 3, C_OUT))])
    assert [(p.first, p.second) for p in cmp.pairs] == [("A", "B"), ("A", "C"), ("B", "C")]
    assert cmp.beats_c == {"A": ["S2"], "B": ["S2", "S4"]}
    text = markdown(cmp)
    assert "| S4 | 0/1 | 1/3 | 0/3 |" in text                 # per-scenario table
    assert "Where another configuration beats C" in text


@pytest.mark.parametrize("change", ["split", "manifest", "scenarios", "same_config"])
def test_reports_that_do_not_pair_are_refused(tmp_path: Path, change: str) -> None:
    a = report(tmp_path, "A", 1, A_OUT)
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    if change == "same_config":
        other = report(other_dir, "A", 1, A_OUT)
    else:
        other = report(other_dir, "C", 3,
                       {**C_OUT, "S5": [True] * 3} if change == "scenarios" else C_OUT,
                       split="dev" if change == "split" else "heldout",
                       manifest="n" * 64 if change == "manifest" else "m" * 64)
    with pytest.raises(ValueError):
        compare([load(a), load(other)])


def test_passes_that_used_up_the_turn_budget_are_counted(tmp_path: Path) -> None:
    b_out = {"S1": [True] * 3, "S2": [True, False, False], "S3": [False] * 3, "S4": [False] * 3}
    b = load(report(tmp_path, "B", 3, b_out, budget=frozenset({"S2", "S3"})))
    assert b.budget_passes == 1                 # S2's one pass; S3's budget runs all failed
    text = markdown(compare([b, load(report(tmp_path, "C", 3, C_OUT))]))
    assert "| 1/4 |" in text                    # passes at budget / passes


def test_a_report_missing_runs_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="expected 3 runs per scenario"):
        load(report(tmp_path, "C", 3, {**C_OUT, "S2": [True, True]}))


def test_a_partially_consumed_report_is_marked(tmp_path: Path) -> None:
    a = report(tmp_path, "A", 1, A_OUT, declarations=("2026-11-18: fixed from held-out",))
    text = markdown(compare([load(a), load(report(tmp_path, "C", 3, C_OUT))]))
    assert "**A: partially consumed.**" in text


def test_the_cli_writes_a_comparison(tmp_path: Path, capsys: pytest.CaptureFixture[str]
                                     ) -> None:
    a, c = report(tmp_path, "A", 1, A_OUT), report(tmp_path, "C", 3, C_OUT)
    out = tmp_path / "out"
    assert main(["compare", str(a), str(c), "--out", str(out)]) == 0
    [md] = out.glob("*-compare-AC-heldout.md")
    assert md.with_suffix(".json").exists()
    assert "| A vs C | 1 | 1 | 1 | 1 | 1.0000 |" in md.read_text()
    assert main(["compare", str(a), str(report(tmp_path, "B", 3, C_OUT, split="dev")),
                 "--out", str(out)]) == 2
    assert "cannot compare" in capsys.readouterr().err


def test_one_configuration_is_paired_across_models(tmp_path: Path) -> None:
    """06 "Model-size experiment": C with the 3B model against C with the 7B model."""
    paths = []
    a_k3 = {s: r * 3 for s, r in A_OUT.items()}
    for model, outcomes in (("qwen2.5:3b", C_OUT), ("qwen2.5:7b", a_k3)):
        (d := tmp_path / model.replace(":", "_")).mkdir()
        path = report(d, "C", 3, outcomes)
        body = json.loads(path.read_text())
        body["meta"]["model"] = model
        path.write_text(json.dumps(body))
        paths.append(path)
    with pytest.raises(ValueError, match="one report per configuration"):
        compare([load(p) for p in paths])
    cmp = compare([load(p, label_model=True) for p in paths])
    assert [c.config for c in cmp.configs] == ["C (qwen2.5:3b)", "C (qwen2.5:7b)"]
    assert cmp.beats_c == {}                     # "beats C" is about configurations, not models
    assert "| C (qwen2.5:3b) vs C (qwen2.5:7b) |" in markdown(cmp)
    out = tmp_path / "out"
    assert main(["compare", *map(str, paths), "--label-model", "--out", str(out)]) == 0
    [md] = out.glob("*-compare-C_qwen2_5_3b_C_qwen2_5_7b-heldout.md")
    assert md.exists()
