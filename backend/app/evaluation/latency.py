"""Latency profile from benchmark reports (Phase 7): where the time of a scenario-run goes.

Reads report JSONs. Every report has the end-to-end latency and LLM-call count of each
scenario-run; reports written after Phase 7 step 6 also carry ``profile`` (``duration_ms`` per
graph/playbook node, per tool and per LLM purpose, from the run's own rows). Older reports give
the end-to-end view only. Nothing here is graded.
"""

import json
import math
from pathlib import Path
from typing import Any


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile (q in [0, 100]); the empty list gives NaN."""
    if not values:
        return math.nan
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


def _row(name: str, values: list[float], unit: str) -> str:
    return (f"| {name} | {len(values)} | {percentile(values, 50):.{_digits(unit)}f} | "
            f"{percentile(values, 95):.{_digits(unit)}f} | {max(values):.{_digits(unit)}f} |")


def _digits(unit: str) -> int:
    return 3 if unit == "s" else 0


def _section(title: str, groups: dict[str, list[float]], unit: str) -> list[str]:
    if not groups:
        return []
    lines = [f"**{title}** ({unit})", "", "| Name | n | p50 | p95 | max |", "|---|---|---|---|---|"]
    lines += [_row(name, vals, unit) for name, vals in sorted(
        groups.items(), key=lambda kv: -percentile(kv[1], 50))]
    return [*lines, ""]


def profile_markdown(paths: list[Path]) -> str:
    out = ["# Latency profile", "",
           "From benchmark report JSONs. p50/p95 are nearest-rank percentiles over scenario-runs "
           "(end to end) or over individual steps, tool calls and LLM calls. Diagnostic only.", ""]
    for path in paths:
        report: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        meta, runs = report["meta"], report["runs"]
        out += [f"## {path.stem}", "",
                f"Config {meta['config']}, split {meta['split']}, model `{meta['model']}`, "
                f"git `{meta.get('git_sha', '')[:7]}`; {len(runs)} scenario-runs.", ""]
        end_to_end = [float(r["latency_s"]) for r in runs]
        calls = [float(r["llm_calls"]) for r in runs]
        out += ["| End to end | n | p50 | p95 | max |", "|---|---|---|---|---|",
                _row("scenario-run latency (s)", end_to_end, "s"),
                _row("LLM calls per scenario-run", calls, "n"), ""]
        merged: dict[str, dict[str, list[float]]] = {"nodes": {}, "tools": {}, "llm": {}}
        for r in runs:
            for kind, groups in (r.get("profile") or {}).items():
                for name, values in groups.items():
                    merged.setdefault(kind, {}).setdefault(name, []).extend(map(float, values))
        if not any(merged.values()):
            out += ["*No per-step profile in this report (written before Phase 7 step 6).*", ""]
            continue
        out += _section("Steps by node", merged["nodes"], "ms")
        out += _section("Tool calls by tool", merged["tools"], "ms")
        out += _section("LLM calls by purpose", merged["llm"], "ms")
    return "\n".join(out).rstrip() + "\n"
