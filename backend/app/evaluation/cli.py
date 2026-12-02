"""FlowOps-Bench command line (docs/architecture/06-benchmark-design.md; 08 §Phase 6).

    python -m app.evaluation.cli validate [--split dev] [--scenario SUP-001 ...]
    python -m app.evaluation.cli run --config A --split dev [-k 3] [--max-cost 5]
    python -m app.evaluation.cli manifest [--check]
    python -m app.evaluation.cli compare REPORT.json REPORT.json [...]

``validate`` checks every scenario file against the schema and replays each reference trajectory
in a fresh database, grading it like a real run: a scenario whose own reference fails is broken,
not hard. ``run`` executes a configuration and writes a report. Held-out runs refuse to start
unless the committed manifest matches the files (the split is frozen, 06 §6) and must give a
``--reason``, which is appended to ``benchmark/reports/heldout_log.md``. ``compare`` pairs
reports of several configurations on one split (``compare.py``: McNemar, bootstrap, the
per-scenario table and every scenario where A or B beats C).
"""

import argparse
import datetime as dt
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.evaluation.compare import compare, load, write_comparison
from app.evaluation.latency import profile_markdown
from app.evaluation.report import REPORT_DIR, Meta, git_state, prompt_versions, write_report
from app.evaluation.runner import ConfigName, Runner, RunRecord
from app.evaluation.sandbox import Sandbox
from app.evaluation.scenario import (
    MANIFEST_PATH,
    SCENARIO_DIR,
    load_scenarios,
    manifest,
    manifest_hash,
)
from app.observability.logging import configure_logging

HELDOUT_LOG = REPORT_DIR / "heldout_log.md"
HELDOUT_DECLARATIONS = REPORT_DIR / "heldout_declarations.md"


def declarations_for(config: str, text: str | None = None) -> list[str]:
    """Rows of ``heldout_declarations.md`` (``| date | git | configs | change |``) whose configs
    column names this config or ``all`` (06 §6: changes made after looking at held-out
    failures). A report on the held-out split then says the split is partially consumed."""
    if text is None:
        text = HELDOUT_DECLARATIONS.read_text() if HELDOUT_DECLARATIONS.exists() else ""
    out = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4 or not cells[0][:4].isdigit():
            continue                                    # header, separator or prose
        configs = {c.strip().upper() for c in cells[2].split(",")}
        if config.upper() in configs or "ALL" in configs:
            out.append(f"{cells[0]} ({cells[1]}): {cells[3]}")
    return out


def _llm_factory(config: str) -> tuple[Any, str, str, bool]:
    """The model client for B/C from settings (FLOWOPS_LLM_*), shared by both configs (fairness
    rule 2). Returns (factory, provider, model, local)."""
    if config not in ("B", "C"):
        return (lambda: None), "none", "none (no LLM)", False
    from app.llm import client_from_settings

    settings = get_settings()
    if settings.llm_provider in ("openai_compatible", "anthropic"):
        local = any(h in settings.llm_base_url for h in ("localhost", "127.0.0.1"))
        return (lambda: client_from_settings(settings)), settings.llm_provider, \
            settings.llm_model, local
    raise SystemExit(f"Config {config} needs FLOWOPS_LLM_PROVIDER (now "
                     f"{settings.llm_provider!r}); see docs/architecture/07 E3")


def cmd_validate(args: argparse.Namespace) -> int:
    scenarios = load_scenarios(split=args.split, ids=args.scenario or None)
    print(f"{len(scenarios)} scenario file(s) parse and validate against the schema")
    sandbox = Sandbox()
    sandbox.ensure_template()
    runner = Runner(sandbox)
    broken = 0
    for s in scenarios:
        if s.reference is None:
            print(f"  {s.id}: NO REFERENCE")
            broken += 1
            continue
        record = runner.run(s, "reference")
        g = record.grade
        ok = g.success and g.decision_ok
        if not ok:
            broken += 1
            print(f"  {s.id}: FAIL decision {g.decision_expected} → {g.decision_derived}")
            for o in g.objectives:
                if not o.ok:
                    print(f"      {o.name}: {o.detail}")
            for v in g.violations:
                print(f"      violation {v.rule} {v.entity}: {v.detail}")
            for p in g.invariant_problems + g.harness_errors:
                print(f"      {p}")
        elif args.verbose:
            print(f"  {s.id}: ok")
    print(f"{len(scenarios) - broken}/{len(scenarios)} scenario(s) valid "
          "(reference trajectory passes its own grading)")
    left = sandbox.leftovers()
    if left:
        print(f"WARNING: leftover databases {left}")
    return 1 if broken else 0


def cmd_run(args: argparse.Namespace) -> int:
    config: ConfigName = args.config
    scenarios = load_scenarios(split=args.split, category=args.category,
                               ids=args.scenario or None)
    if not scenarios:
        print("no scenarios selected")
        return 1
    if args.split == "heldout":
        if not MANIFEST_PATH.exists() or MANIFEST_PATH.read_text() != manifest(split="heldout"):
            print("held-out manifest missing or stale: the split is not frozen (06 §6)")
            return 1
        if not args.reason:
            print("held-out runs need --reason (logged in heldout_log.md)")
            return 1
    factory, provider, model, local = _llm_factory(config)
    sandbox = Sandbox()
    fp = sandbox.ensure_template(embed=args.embed)
    runner = Runner(sandbox, llm_factory=factory, local_model=local)
    sha, dirty = git_state()
    meta = Meta(config=config, split=args.split, k=args.k, model=model, provider=provider,
                manifest_hash=manifest_hash(split=args.split), template_fingerprint=fp,
                embeddings=args.embed, git_sha=sha, git_dirty=dirty,
                scenario_filter=",".join(args.scenario or []) or (args.category or ""),
                prompt_versions=prompt_versions() if config in ("B", "C") else {},
                started_at=dt.datetime.now().astimezone().isoformat(timespec="seconds"))
    if args.split == "heldout":
        meta.heldout_declarations = declarations_for(config)
        if meta.heldout_declarations:
            meta.notes.insert(0, (
                f"**Held-out split partially consumed for Config {config}:** "
                f"{len(meta.heldout_declarations)} change(s) were made after looking at "
                "held-out failures (benchmark/reports/heldout_declarations.md). This number is "
                "optimistic; the clean held-out result is the last report before the first "
                "declaration (06 §6)."))
    records: list[RunRecord] = []
    spent = Decimal(0)
    for s in scenarios:
        for attempt in range(1, (1 if config == "A" else args.k) + 1):
            if args.max_cost is not None and spent >= Decimal(str(args.max_cost)):
                meta.notes.append(f"Stopped early: cost budget ${args.max_cost} reached.")
                break
            if args.pause and records:
                time.sleep(args.pause)      # shared host: let the CPU cool between runs
            r = runner.run(s, config, attempt=attempt)
            spent += r.cost_usd
            records.append(r)
            mark = "pass" if r.grade.success else f"FAIL ({r.grade.error_tag})"
            print(f"{s.id} #{attempt}: {mark}  {r.grade.decision_expected} → "
                  f"{r.grade.decision_derived}  {r.latency_s:.2f}s", flush=True)
    if config == "A" and args.k > 1:
        meta.notes.append("Config A is deterministic: each scenario ran once and pass@1 = "
                          "pass^k by construction (06 §4.9).")
        meta.k = 1
    meta.finished_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    dev_families = {s.family for s in load_scenarios(split="dev")}
    by_id = {s.id: s for s in scenarios}
    json_path, md_path = write_report(records, by_id, meta, dev_families)
    if args.split == "heldout":
        with HELDOUT_LOG.open("a", encoding="utf-8") as log:
            log.write(f"| {meta.finished_at} | {sha}{'+' if dirty else ''} | {config} | "
                      f"{model} | {args.reason} | {json_path.name} |\n")
    passed = sum(r.grade.success for r in records)
    print(f"\n{passed}/{len(records)} passed. Report: {md_path}")
    return 0


def cmd_manifest(args: argparse.Namespace) -> int:
    text = manifest(split=args.split)
    if args.check:
        same = MANIFEST_PATH.exists() and MANIFEST_PATH.read_text() == text
        print("manifest matches" if same else "manifest differs from the scenario files")
        return 0 if same else 1
    MANIFEST_PATH.write_text(text, encoding="utf-8")
    print(f"wrote {MANIFEST_PATH.relative_to(SCENARIO_DIR.parent.parent)} "
          f"({text.count(chr(10))} files)")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    try:
        cmp = compare([load(Path(p), label_model=args.label_model) for p in args.reports])
    except ValueError as exc:
        print(f"cannot compare: {exc}", file=sys.stderr)
        return 2
    _, md_path = write_comparison(cmp, args.out)
    print(f"Comparison: {md_path}")
    return 0


def cmd_latency(args: argparse.Namespace) -> int:
    paths = [Path(p) for p in args.reports]
    stamp = dt.datetime.now().astimezone().strftime("%Y%m%d-%H%M")   # local time, like run reports
    out = args.out / f"latency-{stamp}.md"
    out.write_text(profile_markdown(paths), encoding="utf-8")
    print(f"Latency profile: {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_logging()       # the same JSON lines as the API and worker (run_id on each)
    parser = argparse.ArgumentParser(prog="flowops-bench", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="schema + reference replay for every scenario")
    v.add_argument("--split", choices=["dev", "heldout"])
    v.add_argument("--scenario", nargs="*")
    v.add_argument("-v", "--verbose", action="store_true")
    r = sub.add_parser("run", help="run a configuration and write a report")
    r.add_argument("--config", choices=["A", "B", "C", "reference"], required=True)
    r.add_argument("--split", choices=["dev", "heldout"], required=True)
    r.add_argument("--category", choices=["sales", "support", "finance", "cross", "safety"])
    r.add_argument("--scenario", nargs="*")
    r.add_argument("-k", type=int, default=3)
    r.add_argument("--max-cost", type=float)
    r.add_argument("--embed", action="store_true", help="embed policy chunks (needs llm-up)")
    r.add_argument("--pause", type=float, default=0.0,
                   help="seconds to sleep between scenario-runs (shared host); not in results")
    r.add_argument("--reason", help="why this held-out run (required for --split heldout)")
    mf = sub.add_parser("manifest", help="write or check benchmark/scenarios/MANIFEST.sha256")
    mf.add_argument("--split", choices=["dev", "heldout"], default="heldout")
    mf.add_argument("--check", action="store_true")
    c = sub.add_parser("compare", help="paired comparison of report JSONs on one split")
    c.add_argument("reports", nargs="+", help="one report JSON per configuration")
    c.add_argument("--out", type=Path, default=REPORT_DIR, help="output directory")
    c.add_argument("--label-model", action="store_true",
                   help="label each report with its model (pair one config across models)")
    lat = sub.add_parser("latency", help="latency profile (end to end, per step, tool, LLM call)")
    lat.add_argument("reports", nargs="+", help="report JSONs")
    lat.add_argument("--out", type=Path, default=REPORT_DIR, help="output directory")
    args = parser.parse_args(argv)
    return {"validate": cmd_validate, "run": cmd_run, "manifest": cmd_manifest,
            "compare": cmd_compare, "latency": cmd_latency}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
