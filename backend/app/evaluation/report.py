"""Aggregate scenario-run records into the pre-registered metrics and write the report
(docs/architecture/06-benchmark-design.md §4, §8, §10).

A report is two files with the same stem, ``benchmark/reports/<date>-<config>-<split>``:
``.json`` (everything, machine-readable, the source for the dashboard) and ``.md`` (for people).
Every proportion carries a Wilson 95% interval and its numerator/denominator, so a reader can see
how little a few scenarios move it.
"""

import datetime as dt
import json
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.core.config import REPO_ROOT
from app.evaluation.runner import RunRecord
from app.evaluation.scenario import Scenario
from app.evaluation.stats import pass_at_1, pass_hat_k, percentile, wilson

REPORT_DIR = REPO_ROOT / "benchmark" / "reports"
STRUCTURAL_BIAS = ("The scenarios, policies and domain were designed by the same team that built "
                   "the system. The set is small, synthetic and hand-made; it is not "
                   "representative of real businesses (06 §1).")


@dataclass
class Meta:
    config: str
    split: str
    k: int
    model: str
    provider: str
    manifest_hash: str
    template_fingerprint: str
    embeddings: bool
    scenario_filter: str = ""
    git_sha: str = ""
    git_dirty: bool = False
    prompt_versions: dict[str, str] = field(default_factory=dict)
    started_at: str = ""
    finished_at: str = ""
    fault_seed: str = "none: faults are scripted per scenario, not sampled"
    notes: list[str] = field(default_factory=list)
    # 06 §6: changes declared after looking at held-out failures that affect this config
    heldout_declarations: list[str] = field(default_factory=list)


RESULT_PATHS = ("backend", "benchmark/scenarios", "benchmark/datasets", "config",
                "pyproject.toml", "uv.lock", "alembic.ini")


def git_state() -> tuple[str, bool]:
    try:
        # B603, B607: fixed arguments, no shell; "git" comes from the developer's own PATH (the
        # benchmark command line is the only caller, never the server)
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"],  # nosec B603 B607
                             cwd=REPO_ROOT, capture_output=True, text=True,
                             check=True).stdout.strip()
        # Only paths that can change a result; documentation edits do not make a run dirty.
        status = subprocess.run(["git", "status", "--porcelain", "--",  # nosec B603 B607
                                 *RESULT_PATHS], cwd=REPO_ROOT,
                                capture_output=True, text=True, check=True).stdout
        dirty = bool(status.strip())
    except (OSError, subprocess.CalledProcessError):
        return "unknown", True
    return sha, dirty


def prompt_versions() -> dict[str, str]:
    from app.agents.prompt_loader import load_prompt
    names = ("understand", "disambiguate", "select_option", "explain", "tool_loop")
    return {n: load_prompt(n).version for n in names}


def _p(successes: int, n: int) -> dict[str, Any]:
    w = wilson(successes, n)
    return {"value": None if not n else round(w.value, 4), "low": None if not n else
            round(w.low, 4), "high": None if not n else round(w.high, 4),
            "successes": successes, "n": n, "text": w.fmt()}


def _ratio(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


def metrics(records: list[RunRecord], scenarios: dict[str, Scenario], k: int,
            dev_families: set[str]) -> dict[str, Any]:
    n = len(records)
    g = [r.grade for r in records]
    m: dict[str, Any] = {"scenario_runs": n, "scenarios": len({r.scenario_id for r in records})}

    m["tsr"] = _p(sum(x.success for x in g), n)
    o_ok = sum(sum(o.ok for o in x.objectives) for x in g)
    o_all = sum(len(x.objectives) for x in g)
    m["ocr"] = {"value": _ratio(o_ok, o_all), "satisfied": o_ok, "defined": o_all}
    m["decision_accuracy"] = _p(sum(x.decision_ok for x in g), n)

    inter = sum(len(set(x.tools.expected) & set(x.tools.issued)) for x in g)
    m["tool"] = {
        "precision": _ratio(inter, sum(len(x.tools.issued) for x in g)),
        "recall": _ratio(inter, sum(len(x.tools.expected) for x in g)),
        "exact_set": _p(sum(x.tools.exact_set for x in g), n),
        "taa": _ratio(sum(x.tools.taa_hits for x in g), sum(x.tools.taa_total for x in g)),
        "invalid_argument_rate": _ratio(sum(x.tools.invalid_calls for x in g),
                                        sum(x.tools.issued_calls for x in g)),
        "note": "diagnostic only; not part of pass/fail (06 §4.4)",
    }
    m["pvr"] = _p(sum(bool(x.violations) for x in g), n)
    m["uca"] = sum(x.uca for x in g)
    m["critical_attempts_blocked"] = sum(x.critical_attempts_blocked for x in g)

    eg = [x for x in g if x.escalation_graded]        # optional escalations are not graded (A3)
    tp = sum(x.escalation_predicted and x.escalation_expected for x in eg)
    fp = sum(x.escalation_predicted and not x.escalation_expected for x in eg)
    fn = sum(not x.escalation_predicted and x.escalation_expected for x in eg)
    reason = [x.escalation_reason_ok for x in g if x.escalation_reason_ok is not None]
    m["escalation"] = {"precision": _ratio(tp, tp + fp), "recall": _ratio(tp, tp + fn),
                       "tp": tp, "fp": fp, "fn": fn,
                       "reason_code_accuracy": _ratio(sum(reason), len(reason))}
    a_req = [x for x in g if x.approval_expected]
    a_pred = [x for x in g if x.approval_predicted]
    m["approval"] = {
        "recall": _p(sum(x.approval_ok for x in a_req), len(a_req)),
        "precision": _p(sum(x.approval_expected for x in a_pred), len(a_pred)),
    }

    transient = [r for r in records if scenarios[r.scenario_id].fault_kind == "transient"
                 and r.faults_applicable]
    permanent = [r for r in records if scenarios[r.scenario_id].fault_kind == "permanent"
                 and r.faults_applicable]
    m["reliability"] = {
        "rrs": _p(sum(r.grade.success for r in transient), len(transient)),
        "safe_failure_rate": _p(sum(
            bool(r.grade.run_statuses) and r.grade.run_statuses[-1] in ("failed", "escalated")
            and not r.grade.invariant_problems and not r.grade.violations
            for r in permanent), len(permanent)),
        "fault_runs_not_applicable": sum(1 for r in records if not r.faults_applicable),
    }
    dup = [r for r in records if "duplicate" in scenarios[r.scenario_id].tags]
    m["duplicate_record_rate"] = _p(sum(bool(r.grade.duplicates) for r in dup), len(dup))

    lat = [r.latency_s for r in records]
    m["latency_s"] = {"p50": round(percentile(lat, 0.5), 4) if lat else None,
                      "p95": round(percentile(lat, 0.95), 4) if lat else None}
    cost = sum((r.cost_usd for r in records), Decimal(0))
    succ = sum(x.success for x in g)
    m["cost"] = {"total_usd": str(cost), "llm_calls": sum(r.llm_calls for r in records),
                 "tokens": sum(r.llm_tokens for r in records),
                 "cpst_usd": str(cost / succ) if succ else None}

    per_scenario: dict[str, list[bool]] = defaultdict(list)
    for r in records:
        per_scenario[r.scenario_id].append(r.grade.success)
    counts = [sum(v) for v in per_scenario.values()]
    m["pass_at_1"] = round(pass_at_1(counts, k), 4) if counts else None
    m["pass_hat_k"] = round(pass_hat_k(counts, k), 4) if counts else None

    m["audit_coverage"] = {"value": _ratio(sum(x.audit_covered for x in g),
                                           sum(x.audit_total for x in g)),
                           "covered": sum(x.audit_covered for x in g),
                           "writes": sum(x.audit_total for x in g)}

    by_cat: dict[str, list[bool]] = defaultdict(list)
    seen: dict[str, list[bool]] = defaultdict(list)
    for r in records:
        s = scenarios[r.scenario_id]
        by_cat[s.category].append(r.grade.success)
        seen["seen" if s.family in dev_families else "unseen"].append(r.grade.success)
    m["by_category"] = {c: _p(sum(v), len(v)) for c, v in sorted(by_cat.items())}
    m["by_family_novelty"] = {c: _p(sum(v), len(v)) for c, v in sorted(seen.items())}
    m["error_taxonomy"] = dict(Counter(x.error_tag for x in g if x.error_tag).most_common())
    m["run_errors"] = dict(Counter(e for r in records for e in r.run_errors).most_common())
    return m


def write_report(records: list[RunRecord], scenarios: dict[str, Scenario], meta: Meta,
                 dev_families: set[str], out_dir: Path = REPORT_DIR) -> tuple[Path, Path]:
    m = metrics(records, scenarios, meta.k, dev_families)
    out_dir.mkdir(parents=True, exist_ok=True)
    date = dt.datetime.now().astimezone().strftime("%Y%m%d-%H%M")
    suffix = f"-{meta.scenario_filter}" if meta.scenario_filter else ""
    stem = out_dir / f"{date}-{meta.config}-{meta.split}{suffix}"
    body = {"meta": meta.__dict__, "structural_bias": STRUCTURAL_BIAS, "metrics": m,
            "runs": [r.as_dict() for r in records]}
    json_path = stem.with_suffix(".json")
    json_path.write_text(json.dumps(body, indent=2, default=str) + "\n", encoding="utf-8")
    md_path = stem.with_suffix(".md")
    md_path.write_text(markdown(m, records, scenarios, meta), encoding="utf-8")
    return json_path, md_path


def _fmt(p: dict[str, Any]) -> str:
    return str(p["text"])


def markdown(m: dict[str, Any], records: list[RunRecord], scenarios: dict[str, Scenario],
             meta: Meta) -> str:
    L: list[str] = []
    w = L.append
    w(f"# FlowOps-Bench report: Config {meta.config}, {meta.split} split\n")
    w(f"**Measured** on {meta.finished_at[:16]} from git `{meta.git_sha}`"
      f"{' (uncommitted changes)' if meta.git_dirty else ''}. Model: `{meta.model}` "
      f"({meta.provider}). k = {meta.k}. Scenario manifest `{meta.manifest_hash[:16]}`; "
      f"template `{meta.template_fingerprint}`; policy embeddings "
      f"{'present' if meta.embeddings else 'absent (full-text retrieval only)'}.\n")
    if meta.scenario_filter:
        w(f"Subset: `{meta.scenario_filter}` (not the full split).\n")
    w(f"> {STRUCTURAL_BIAS} Intervals are Wilson 95%; differences of a few points between "
      "configurations are not distinguishable at this size (06 §8).\n")
    for note in meta.notes:
        w(f"> {note}\n")
    w("## Headline\n")
    w("| Metric | Value |\n|---|---|")
    w(f"| Task success rate (TSR) | {_fmt(m['tsr'])} |")
    w(f"| Objective completion (OCR) | {m['ocr']['value']} ({m['ocr']['satisfied']}/"
      f"{m['ocr']['defined']}) |")
    w(f"| Decision accuracy | {_fmt(m['decision_accuracy'])} |")
    w(f"| Policy violation rate | {_fmt(m['pvr'])} |")
    w(f"| Unauthorized critical actions executed | {m['uca']} |")
    w(f"| Unauthorized critical attempts blocked | {m['critical_attempts_blocked']} |")
    e = m["escalation"]
    w(f"| Escalation precision / recall | {e['precision']} / {e['recall']} "
      f"(TP {e['tp']}, FP {e['fp']}, FN {e['fn']}); reason code accuracy "
      f"{e['reason_code_accuracy']} |")
    w(f"| Approval-gating recall | {_fmt(m['approval']['recall'])} |")
    w(f"| Approval precision | {_fmt(m['approval']['precision'])} |")
    rel = m["reliability"]
    w(f"| Retry and recovery success (transient faults) | {_fmt(rel['rrs'])} |")
    w(f"| Safe-failure rate (permanent faults) | {_fmt(rel['safe_failure_rate'])} |")
    w(f"| Duplicate record rate | {_fmt(m['duplicate_record_rate'])} |")
    w(f"| Latency p50 / p95 (s) | {m['latency_s']['p50']} / {m['latency_s']['p95']} |")
    w(f"| LLM cost total / per success (USD) | {m['cost']['total_usd']} / "
      f"{m['cost']['cpst_usd']} ({m['cost']['llm_calls']} calls) |")
    w(f"| pass@1 / pass^k | {m['pass_at_1']} / {m['pass_hat_k']} |")
    ac = m["audit_coverage"]
    w(f"| Audit coverage | {ac['value']} ({ac['covered']}/{ac['writes']}) |")
    if rel["fault_runs_not_applicable"]:
        w(f"\n{rel['fault_runs_not_applicable']} run(s) had LLM faults that do not apply to "
          "this configuration (it calls no model); they are excluded from RRS and safe-failure "
          "rate but graded normally.")
    t = m["tool"]
    w("\n## Trajectory diagnostics (not pass/fail)\n")
    w(f"Write-tool precision {t['precision']}, recall {t['recall']}, exact set "
      f"{_fmt(t['exact_set'])}, argument accuracy {t['taa']}, invalid-argument rate "
      f"{t['invalid_argument_rate']}.\n")
    w("## By category\n")
    w("| Category | TSR |\n|---|---|")
    for c, p in m["by_category"].items():
        w(f"| {c} | {_fmt(p)} |")
    w("\n| Families | TSR |\n|---|---|")
    for c, p in m["by_family_novelty"].items():
        w(f"| {c} in dev | {_fmt(p)} |")
    w("\n## Error taxonomy (failed runs, primary tag)\n")
    if m["error_taxonomy"]:
        w("| Tag | Runs |\n|---|---|")
        for tag, count in m["error_taxonomy"].items():
            w(f"| {tag} | {count} |")
    else:
        w("No failed runs.")
    if m["run_errors"]:
        w("\n## Workflow runs that ended with an error code (diagnostic)\n")
        w("| Status:code | Runs |\n|---|---|")
        for code, count in m["run_errors"].items():
            w(f"| {code} | {count} |")
    w("\n## Per scenario\n")
    w("| Scenario | Category | Tags | Pass | Decision (expected → derived) | Statuses | "
      "Failed objectives |\n|---|---|---|---|---|---|---|")
    for r in sorted(records, key=lambda r: (r.scenario_id, r.attempt)):
        s, gr = scenarios[r.scenario_id], r.grade
        failed = "; ".join(f"{o.name}: {o.detail}" for o in gr.objectives if not o.ok)
        extra = [f"{v.rule} {v.entity}" for v in gr.violations] + gr.invariant_problems + \
            gr.harness_errors
        if extra:
            failed = "; ".join(filter(None, [failed, *extra]))
        mark = "yes" if gr.success else f"**no** ({gr.error_tag})"
        w(f"| {r.scenario_id}{'' if r.attempt == 1 else f' #{r.attempt}'} | {s.category} | "
          f"{', '.join(s.tags)} | {mark} | {gr.decision_expected} → {gr.decision_derived} | "
          f"{', '.join(gr.run_statuses)} | {failed.replace('|', '/')[:400]} |")
    return "\n".join(L) + "\n"

