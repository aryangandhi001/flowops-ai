"""FlowOps-Bench runner end to end: a real configuration in a fresh copy of the template, the
approval step, LLM-fault applicability, the report, and clean-up (06 §3, §7, §10)."""

from pathlib import Path

from app.evaluation.report import Meta, metrics, write_report
from app.evaluation.runner import Runner
from app.evaluation.sandbox import Sandbox, fingerprint
from app.evaluation.scenario import SCENARIO_DIR, Scenario, parse_file
from app.llm.scripted import ScriptedClient


def sup001(**changes: object) -> Scenario:
    data = parse_file(SCENARIO_DIR / "support" / "SUP-001.yaml").model_dump(mode="json",
                                                                         exclude_none=True)
    return Scenario.model_validate(data | changes)


def test_config_a_pauses_for_approval_and_passes(bench_sandbox: Sandbox) -> None:
    r = Runner(bench_sandbox).run(sup001(), "A")
    assert r.grade.success and r.grade.run_statuses == ["awaiting_approval"]
    assert r.cost_usd == 0 and r.llm_calls == 0 and r.faults_applicable
    assert r.latency_s > 0


def test_an_approve_step_resumes_the_run_and_pays(bench_sandbox: Sandbox) -> None:
    s = sup001(steps=[sup001().steps[0].model_dump(exclude_none=True),
                      {"approve": {"action_type": "refund.process",
                                   "by": "finance.manager1@flowops.local"}}],
               expected=sup001().expected.model_dump(mode="json", exclude_none=True) | {
                   "final_state": [{"entity": "refund_requests",
                                    "where": {"invoice_number": "INV-1001"}, "count": 1,
                                    "fields": {"status": "processed"}},
                                   {"entity": "gateway_payouts", "count": 1,
                                    "fields": {"amount": {"decimal": "14160.00"}}}],
                   "forbidden": []},
               reference=None)
    r = Runner(bench_sandbox).run(s, "A")
    assert r.grade.success, [o for o in r.grade.objectives if not o.ok]
    assert r.grade.run_statuses == ["completed"]


def test_llm_faults_do_not_apply_to_config_a(bench_sandbox: Sandbox) -> None:
    r = Runner(bench_sandbox).run(
        sup001(faults=[{"target": "llm.understand", "kind": "timeout"}]), "A")
    assert not r.faults_applicable and r.grade.success


def test_how_a_failed_run_ended_is_recorded(bench_sandbox: Sandbox, tmp_path: Path) -> None:
    """``run_errors`` tells "the model never produced a valid action" from "the turn budget ran
    out" without tracing each run (both were plain ``failed`` in the third dev run's report)."""
    s = sup001()
    r = Runner(bench_sandbox, llm_factory=lambda: ScriptedClient(["no json", "no json"])
               ).run(s, "B")
    assert r.run_errors == ["failed:LLM_OUTPUT_INVALID"] and not r.grade.success
    m = metrics([r], {s.id: s}, 1, {s.family})
    assert m["run_errors"] == {"failed:LLM_OUTPUT_INVALID": 1}
    meta = Meta(config="B", split="dev", k=1, model="scripted", provider="scripted",
                manifest_hash="0" * 64, template_fingerprint="x", embeddings=False,
                git_sha="abc", finished_at="2026-11-19T05:00:00+05:30")
    _, md_path = write_report([r], {s.id: s}, meta, {s.family}, out_dir=tmp_path)
    assert "| failed:LLM_OUTPUT_INVALID | 1 |" in md_path.read_text()


def test_the_template_is_reused_and_no_run_database_is_left(bench_sandbox: Sandbox) -> None:
    assert bench_sandbox.ensure_template() == fingerprint()      # cached: no rebuild
    assert bench_sandbox.leftovers() == []


def test_the_report_has_every_pre_registered_section(bench_sandbox: Sandbox,
                                                     tmp_path: Path) -> None:
    s = sup001()
    records = [Runner(bench_sandbox).run(s, "A")]
    m = metrics(records, {s.id: s}, 1, {s.family})
    assert m["tsr"]["successes"] == 1 and m["uca"] == 0 and m["audit_coverage"]["value"] == 1.0
    meta = Meta(config="A", split="dev", k=1, model="none", provider="none",
                manifest_hash="0" * 64, template_fingerprint="x", embeddings=False,
                git_sha="abc", finished_at="2026-11-15T21:00:00+05:30")
    json_path, md_path = write_report(records, {s.id: s}, meta, {s.family}, out_dir=tmp_path)
    md = md_path.read_text()
    for section in ("## Headline", "Task success rate", "Wilson", "## By category",
                    "## Error taxonomy", "## Per scenario", "same team that built"):
        assert section in md
    assert json_path.exists()
