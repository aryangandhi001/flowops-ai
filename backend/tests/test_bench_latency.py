"""Latency profile (Phase 7): percentiles and the report built from benchmark JSONs."""

import json
import math
from pathlib import Path

import pytest

from app.evaluation.latency import percentile, profile_markdown


def test_nearest_rank_percentiles() -> None:
    values = [float(v) for v in range(1, 101)]
    assert percentile(values, 50) == 50 and percentile(values, 95) == 95
    assert percentile([7.0], 95) == 7 and math.isnan(percentile([], 50))


def _report(path: Path, runs: list[dict[str, object]]) -> Path:
    path.write_text(json.dumps({"meta": {"config": "C", "split": "dev", "model": "m",
                                         "git_sha": "abcdef123"}, "runs": runs}))
    return path


def test_profile_shows_end_to_end_and_per_step_rows(tmp_path: Path) -> None:
    new = _report(tmp_path / "new.json", [
        {"latency_s": 1.5, "llm_calls": 2,
         "profile": {"nodes": {"understand": [900], "execute": [40]},
                     "tools": {"request_refund": [12, 18]}, "llm": {"understand": [880]}}},
        {"latency_s": 0.5, "llm_calls": 0, "profile": {"nodes": {"execute": [30]},
                                                        "tools": {}, "llm": {}}}])
    old = _report(tmp_path / "old.json", [{"latency_s": 2.0, "llm_calls": 3}])
    md = profile_markdown([new, old])
    assert "| scenario-run latency (s) | 2 | 0.500 | 1.500 | 1.500 |" in md
    assert "| execute | 2 | 30 | 40 | 40 |" in md
    assert "| request_refund | 2 | 12 | 18 | 18 |" in md
    # slowest node first, and an old report says it has no per-step profile
    assert md.index("| understand | 1 | 900") < md.index("| execute | 2")
    assert "No per-step profile in this report" in md


@pytest.mark.parametrize("q", [0, 100])
def test_percentile_bounds(q: float) -> None:
    assert percentile([3.0, 1.0, 2.0], q) == (1.0 if q == 0 else 3.0)
