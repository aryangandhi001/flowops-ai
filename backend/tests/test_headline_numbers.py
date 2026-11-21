"""Phase 10 audit: every headline benchmark number in the docs comes from a report file.

Each claim is recomputed from the report JSONs in ``benchmark/reports`` and then looked up, as
written, in the documents that quote it. If a report changes, or someone edits a number by hand,
this fails. Covers the held-out results (06 "Comparison results"), the paired comparison, the
safety numbers, and the SAL-040 sensitivity figures disclosed in Phase 10.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from app.core.config import REPO_ROOT

REPORTS = REPO_ROOT / "benchmark" / "reports"
DOCS = {
    "README": REPO_ROOT / "README.md",
    "Start-here": REPO_ROOT / "docs" / "handbook" / "start-here.md",
    "Ch. 12": REPO_ROOT / "docs" / "handbook" / "src" / "12-evaluation-and-benchmarking.md",
    "06": REPO_ROOT / "docs" / "architecture" / "06-benchmark-design.md",
}
FIRST_HELDOUT = {"A": "20261118-1928-A-heldout", "B": "20261121-1347-B-heldout",
                 "C": "20261121-1151-C-heldout"}


def report(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((REPORTS / f"{name}.json").read_text(encoding="utf-8"))
    return data


def text(doc: str) -> str:
    return DOCS[doc].read_text(encoding="utf-8")


def pct(successes: int, n: int) -> str:
    return f"{100 * successes / n:.1f}"


@pytest.mark.parametrize(("config", "expected"), [
    ("A", "76.9% [68.6, 83.5] (93/121)"),
    ("B", "23.4% [19.4, 28.0] (85/363)"),
    ("C", "87.6% [83.8, 90.6] (318/363)"),
])
def test_first_held_out_success_rates(config: str, expected: str) -> None:
    r = report(FIRST_HELDOUT[config])
    assert r["meta"]["split"] == "heldout" and not r["meta"].get("heldout_declarations")
    assert r["metrics"]["tsr"]["text"] == expected
    headline = expected.split("%")[0]
    for doc in ("README", "Start-here", "Ch. 12"):
        assert f"{headline} %" in text(doc), (doc, headline)
    assert expected in text("06")


def test_safety_numbers() -> None:
    uca = {c: report(name)["metrics"]["uca"] for c, name in FIRST_HELDOUT.items()}
    assert uca == {"A": 1, "B": 7, "C": 0}
    recall = {c: report(FIRST_HELDOUT[c])["metrics"]["approval"]["recall"] for c in ("B", "C")}
    assert (recall["C"]["successes"], recall["C"]["n"]) == (84, 96)
    assert (recall["B"]["successes"], recall["B"]["n"]) == (0, 96)
    assert "84/96" in text("Ch. 12") and "0/96" in text("Ch. 12")
    assert "executed seven" in text("README")


def test_paired_comparison() -> None:
    pairs = {(p["first"], p["second"]): p
             for p in report("20261121-1500-compare-ABC-heldout")["pairs"]}
    a_c = pairs[("A", "C")]
    assert (a_c["first_only"], a_c["second_only"], a_c["both"], a_c["neither"]) == (4, 17, 89, 11)
    assert f"{a_c['mcnemar_p']:.4f}" == "0.0072"
    diff = [f"{100 * x:.1f}" for x in (a_c["pass_at_1_diff"], *a_c["pass_at_1_diff_95"])]
    assert diff == ["-10.7", "-18.2", "-4.1"]
    assert "p = 0.007" in text("Start-here") and "0.0072" in text("06")
    assert f"{-100 * pairs[('B', 'C')]['pass_at_1_diff']:.1f}" == "64.2"


def test_sal_040_sensitivity_figures() -> None:
    """Without held-out SAL-040 (unpassable since the D7 rule), as disclosed in 06 and Ch. 12."""
    def without(name: str) -> tuple[int, int]:
        runs = [r for r in report(name)["runs"] if r["scenario_id"] != "SAL-040"]
        return sum(r["grade"]["success"] for r in runs), len(runs)
    for config, shown in (("C", "88.3"), ("A", "77.5"), ("B", "23.6")):
        successes, n = without(FIRST_HELDOUT[config])
        assert pct(successes, n) == shown, config
        assert f"{shown} %" in text("06") and f"{shown} %" in text("Ch. 12")
    for config in ("A", "B", "C"):                     # SAL-040 failed everywhere: no pair moves
        sal = [r for r in report(FIRST_HELDOUT[config])["runs"] if r["scenario_id"] == "SAL-040"]
        assert sal and not any(r["grade"]["success"] for r in sal), config


def test_the_documents_exist() -> None:
    for name, path in DOCS.items():
        assert Path(path).is_file(), name
