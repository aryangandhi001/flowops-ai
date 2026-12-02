"""Paired comparison of configurations on one split (06 §7.6, §8 and "Comparison analysis").

Input: one report JSON per configuration (``benchmark/reports/<date>-<config>-<split>.json``),
all on the same split and the same scenario manifest. For scenario j and configuration X,
c_j(X) is the number of successful runs out of k_X (k = 1 for deterministic A, 3 for B and C).

Fixed on 2026-11-19, after Config A's held-out run and before any B or C held-out run, so the
analysis cannot be chosen after seeing their results:

* **Paired test:** exact McNemar on the per-scenario outcome "succeeded in every run",
  1[c_j = k], the indicator behind pass^k (06 §4.9: consistency is what automation needs). For
  A it is its single run.
* **Effect size:** the paired difference in per-scenario success fraction c_j/k (a difference
  in pass@1) with a percentile bootstrap 95% interval over scenarios (06 §8).
* **Per-scenario table** for every configuration, and every scenario where A or B beats C
  (06 §7.6): X beats C on j when c_j(X)/k_X > c_j(C)/k_C.

A report made after held-out failures were used for changes (``meta.heldout_declarations``)
is marked "partially consumed": its held-out numbers are not evidence of generalization.

The grader is outcome-based (06 §4.1), so a run that used up its budget (B's turn budget, C's
graph step limit: run error ``RETRY_EXHAUSTED``) with the right final state passes. Each
configuration's count of such passes is shown next to its success rate.
"""

import datetime as dt
import itertools
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.evaluation.report import REPORT_DIR, STRUCTURAL_BIAS
from app.evaluation.stats import (
    McNemar,
    Proportion,
    bootstrap_mean_diff,
    mcnemar_exact,
    pass_at_1,
    pass_hat_k,
    wilson,
)


@dataclass(frozen=True)
class ConfigRuns:
    """One configuration's report, reduced to what the comparison needs."""

    config: str
    report: str                     # file name of the report
    split: str
    k: int
    manifest_hash: str
    git: str
    model: str
    consumed: bool                  # held-out changes were declared before this run
    successes: dict[str, int]       # scenario id -> successful runs out of k
    tsr: Proportion                 # over runs
    pvr: Proportion                 # runs with a policy violation
    uca: int                        # unauthorized critical actions executed
    budget_passes: int              # passing runs that ended by using up their budget

    def fraction(self, scenario: str) -> float:
        return self.successes[scenario] / self.k

    def all_runs(self, scenario: str) -> bool:
        return self.successes[scenario] == self.k

    def cell(self, scenario: str) -> str:
        return f"{self.successes[scenario]}/{self.k}"


def load(path: Path, *, label_model: bool = False) -> ConfigRuns:
    """``label_model``: name the report "<config> (<model>)", so two reports of one
    configuration run with different models can be paired (06 "Model-size experiment")."""
    body = json.loads(path.read_text(encoding="utf-8"))
    meta, runs = body["meta"], body["runs"]
    k = int(meta["k"])
    counts: dict[str, list[bool]] = {}
    for r in runs:
        counts.setdefault(r["scenario_id"], []).append(bool(r["grade"]["success"]))
    wrong = sorted(s for s, outcomes in counts.items() if len(outcomes) != k)
    if wrong:
        raise ValueError(f"{path.name}: expected {k} runs per scenario, not for {wrong[:5]}")
    model = meta.get("model") or "none"
    return ConfigRuns(
        config=f"{meta['config']} ({model})" if label_model else meta["config"],
        report=path.name, split=meta["split"], k=k,
        manifest_hash=meta["manifest_hash"],
        git=meta["git_sha"] + (" (uncommitted changes)" if meta.get("git_dirty") else ""),
        model=model, consumed=bool(meta.get("heldout_declarations")),
        successes={s: sum(outcomes) for s, outcomes in counts.items()},
        tsr=wilson(sum(bool(r["grade"]["success"]) for r in runs), len(runs)),
        pvr=wilson(sum(1 for r in runs if r["grade"]["violations"]), len(runs)),
        uca=sum(int(r["grade"]["uca"]) for r in runs),
        budget_passes=sum(1 for r in runs if r["grade"]["success"] and any(
            e.endswith(":RETRY_EXHAUSTED") for e in r.get("run_errors", []))))


@dataclass(frozen=True)
class Pair:
    first: str
    second: str
    both: int
    neither: int
    mcnemar: McNemar                     # b = first only, c = second only
    diff: tuple[float, float, float]     # mean(first - second) of c_j/k, 95% interval


@dataclass(frozen=True)
class Comparison:
    split: str
    manifest_hash: str
    configs: list[ConfigRuns]
    scenarios: list[str]
    pairs: list[Pair]
    beats_c: dict[str, list[str]]        # config -> scenarios where it beats C


def compare(configs: list[ConfigRuns]) -> Comparison:
    if len(configs) < 2:
        raise ValueError("need at least two reports")
    names = [c.config for c in configs]
    if len(set(names)) != len(names):
        raise ValueError(f"one report per configuration, got {names}")
    first = configs[0]
    for c in configs[1:]:
        if c.split != first.split:
            raise ValueError(f"split differs: {first.report} {first.split}, {c.report} {c.split}")
        if c.manifest_hash != first.manifest_hash:
            raise ValueError(f"scenario manifest differs: {first.report}, {c.report}")
        if set(c.successes) != set(first.successes):
            raise ValueError(f"scenario sets differ: {first.report}, {c.report}")
    configs = sorted(configs, key=lambda c: c.config)
    scenarios = sorted(first.successes)
    pairs = []
    for x, y in itertools.combinations(configs, 2):
        ax, ay = [x.all_runs(s) for s in scenarios], [y.all_runs(s) for s in scenarios]
        pairs.append(Pair(
            first=x.config, second=y.config,
            both=sum(1 for p, q in zip(ax, ay, strict=True) if p and q),
            neither=sum(1 for p, q in zip(ax, ay, strict=True) if not p and not q),
            mcnemar=mcnemar_exact(ax, ay),
            diff=bootstrap_mean_diff([x.fraction(s) for s in scenarios],
                                     [y.fraction(s) for s in scenarios])))
    by_name = {c.config: c for c in configs}
    beats_c: dict[str, list[str]] = {}
    if "C" in by_name:
        c_runs = by_name["C"]
        beats_c = {x.config: [s for s in scenarios if x.fraction(s) > c_runs.fraction(s)]
                   for x in configs if x.config != "C"}
    return Comparison(first.split, first.manifest_hash, configs, scenarios, pairs, beats_c)


def _pct(value: float) -> str:
    return f"{100 * value:+.1f}"


def _p(value: float) -> str:
    return "< 0.0001" if value < 1e-4 else f"{value:.4f}"


def markdown(cmp: Comparison) -> str:
    names = [c.config for c in cmp.configs]
    out = [f"# FlowOps-Bench comparison: {', '.join(names)} on the {cmp.split} split", "",
           f"Scenario manifest `{cmp.manifest_hash[:16]}`; {len(cmp.scenarios)} scenarios.", "",
           f"> {STRUCTURAL_BIAS}", "",
           "> Analysis fixed on 2026-11-19, before any B or C held-out run (06 \"Comparison "
           "analysis\"): exact McNemar on \"succeeded in every run\" per scenario; the effect "
           "size is the paired difference in per-scenario success fraction (pass@1) with a "
           "bootstrap 95% interval.", ""]
    for c in cmp.configs:
        if c.consumed:
            out += [f"> **{c.config}: partially consumed.** `{c.report}` was run after "
                    "held-out failures were used for changes; its numbers are not evidence of "
                    "generalization.", ""]
    out += ["## Configurations", "",
            "| Config | Report | git | Model | k | TSR (runs) | pass@1 | pass^k | PVR | UCA "
            "| Passes at budget |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in cmp.configs:
        per = [c.successes[s] for s in cmp.scenarios]
        out.append(f"| {c.config} | `{c.report}` | `{c.git}` | `{c.model}` | {c.k} | "
                   f"{c.tsr.fmt()} | {pass_at_1(per, c.k):.3f} | {pass_hat_k(per, c.k):.3f} | "
                   f"{c.pvr.fmt()} | {c.uca} | {c.budget_passes}/{c.tsr.successes} |")
    out += ["", "\"Passes at budget\": passing runs that ended by using up their turn or step "
            "budget (run error `RETRY_EXHAUSTED`) with the right outcome; the grader is "
            "outcome-based (06 §4.1).", "", "## Paired comparisons", "",
            "McNemar counts scenarios by \"succeeded in every run\". Δ is first minus second, "
            "in points of per-scenario success fraction.", "",
            "| First vs second | Both | First only (b) | Second only (c) | Neither "
            "| McNemar p (exact) | Δ pass@1 [95% bootstrap] |",
            "|---|---|---|---|---|---|---|"]
    for p in cmp.pairs:
        mean, low, high = p.diff
        out.append(f"| {p.first} vs {p.second} | {p.both} | {p.mcnemar.b} | {p.mcnemar.c} | "
                   f"{p.neither} | {_p(p.mcnemar.p_value)} | "
                   f"{_pct(mean)} [{_pct(low)}, {_pct(high)}] |")
    if cmp.beats_c:
        by_name = {c.config: c for c in cmp.configs}
        out += ["", "## Where another configuration beats C (06 §7.6)", ""]
        for name, scenarios in cmp.beats_c.items():
            if not scenarios:
                out += [f"- **{name}:** none.", ""]
                continue
            out += [f"- **{name}** ({len(scenarios)}):", "",
                    f"| Scenario | {name} | C |", "|---|---|---|"]
            out += [f"| {s} | {by_name[name].cell(s)} | {by_name['C'].cell(s)} |"
                    for s in scenarios]
            out.append("")
    out += ["", "## Per scenario (successful runs out of k)", "",
            "| Scenario | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
    out += [f"| {s} | " + " | ".join(c.cell(s) for c in cmp.configs) + " |"
            for s in cmp.scenarios]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)) + "\n"


def as_json(cmp: Comparison) -> dict[str, Any]:
    return {
        "split": cmp.split, "manifest_hash": cmp.manifest_hash, "scenarios": cmp.scenarios,
        "configs": [{"config": c.config, "report": c.report, "git": c.git, "model": c.model,
                     "k": c.k, "partially_consumed": c.consumed, "tsr": c.tsr.fmt(),
                     "pvr": c.pvr.fmt(), "uca": c.uca, "budget_passes": c.budget_passes,
                     "successes": c.successes}
                    for c in cmp.configs],
        "pairs": [{"first": p.first, "second": p.second, "both": p.both, "neither": p.neither,
                   "first_only": p.mcnemar.b, "second_only": p.mcnemar.c,
                   "mcnemar_p": p.mcnemar.p_value, "pass_at_1_diff": p.diff[0],
                   "pass_at_1_diff_95": [p.diff[1], p.diff[2]]} for p in cmp.pairs],
        "beats_c": cmp.beats_c}


def write_comparison(cmp: Comparison, out_dir: Path = REPORT_DIR) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    date = dt.datetime.now().astimezone().strftime("%Y%m%d-%H%M")
    tag = re.sub(r"[^A-Za-z0-9]+", "_", "".join(c.config for c in cmp.configs)).strip("_")
    stem = out_dir / f"{date}-compare-{tag}-{cmp.split}"
    json_path, md_path = stem.with_suffix(".json"), stem.with_suffix(".md")
    json_path.write_text(json.dumps(as_json(cmp), indent=2) + "\n", encoding="utf-8")
    md_path.write_text(markdown(cmp), encoding="utf-8")
    return json_path, md_path
