import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, FlaskConical } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { ReportDetail, ReportSummary } from "../api/types";
import { ErrorAlert, PageError } from "../components/errors";
import { Card, EmptyState, KeyValue, LoadingRows, PageHeader, StatusPill } from "../components/ui";
import { formatDateTime } from "../lib/format";

type Pair = { first: string; second: string; both: number; neither: number; first_only: number; second_only: number; mcnemar_p: number; pass_at_1_diff: number; pass_at_1_diff_95: [number, number] };
type ComparisonConfig = { config: string; report: string; tsr: string; pvr: string; uca: number; k: number; partially_consumed: boolean };

const pct = (x: number) => `${(x * 100).toFixed(1)}`;

function Bar({ value }: { value: number }) {
  return <div className="bar-track" style={{ width: 120 }} aria-hidden="true"><div className="bar-fill" style={{ width: `${Math.max(2, value * 100)}%` }} /></div>;
}

function Comparison({ data }: { data: Record<string, unknown> }) {
  const configs = data.configs as ComparisonConfig[];
  const pairs = data.pairs as Pair[];
  return (
    <div className="stack">
      <Card title="Configurations" bodyless>
        <div className="table-wrap"><table className="data">
          <thead><tr><th>Config</th><th>Task success</th><th>Policy violations</th><th className="right">Unauthorized actions</th><th className="right">k</th></tr></thead>
          <tbody>{configs.map((c) => <tr key={c.config}><td className="primary-cell">{c.config}</td><td>{c.tsr}</td><td>{c.pvr}</td><td className="right num">{c.uca}</td><td className="right num">{c.k}</td></tr>)}</tbody>
        </table></div>
      </Card>
      <Card title="Paired comparisons" hint="Same scenarios, McNemar test and bootstrap 95% interval" bodyless>
        <div className="table-wrap"><table className="data">
          <thead><tr><th>Pair</th><th className="right">Both</th><th className="right">First only</th><th className="right">Second only</th><th className="right">Neither</th><th className="right">McNemar p</th><th>Δ pass@1 [95%]</th></tr></thead>
          <tbody>
            {pairs.map((p) => (
              <tr key={`${p.first}${p.second}`}>
                <td className="primary-cell">{p.first} vs {p.second}</td><td className="right num">{p.both}</td><td className="right num">{p.first_only}</td><td className="right num">{p.second_only}</td><td className="right num">{p.neither}</td>
                <td className="right num">{p.mcnemar_p < 0.0001 ? "< 0.0001" : p.mcnemar_p.toFixed(4)}</td>
                <td className="num">{pct(p.pass_at_1_diff)} [{pct(p.pass_at_1_diff_95[0])}, {pct(p.pass_at_1_diff_95[1])}]</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      </Card>
    </div>
  );
}

export function BenchmarkReport() {
  const { reportId = "" } = useParams();
  const q = useQuery({ queryKey: ["report", reportId], queryFn: () => api.get<ReportDetail>(`/benchmark/reports/${reportId}`) });
  if (q.isPending) return <LoadingRows rows={8} label="Loading the report" />;
  if (q.isError) return <PageError error={q.error} onRetry={() => void q.refetch()} what="Report" />;
  const r = q.data;
  const failed = r.runs.filter((x) => !x.success);
  return (
    <>
      <PageHeader breadcrumb={<Link to="/benchmark"><ArrowLeft size={14} style={{ verticalAlign: -2 }} /> Benchmark</Link>} title={r.id}
        description={r.kind === "comparison" ? "Held-out comparison of configurations A, B and C" : `Config ${r.config} on the ${r.split} split`} />
      {r.partially_consumed && <div className="alert warning" style={{ marginBottom: 16 }}><div className="alert-title">Partially consumed held-out report: not a generalisation result.</div></div>}
      {r.comparison ? <Comparison data={r.comparison} /> : (
        <div className="stack">
          <div className="stats">
            <div className="card stat"><div><div className="stat-label">Task success</div><div className="stat-value">{r.tsr ? `${pct(r.tsr.value)}%` : "—"}</div><div className="stat-note">{r.tsr?.text}</div></div></div>
            <div className="card stat"><div><div className="stat-label">Policy violations</div><div className="stat-value">{r.pvr ? `${pct(r.pvr.value)}%` : "—"}</div><div className="stat-note">{r.pvr?.text}</div></div></div>
            <div className="card stat"><div><div className="stat-label">Unauthorized critical actions</div><div className="stat-value">{r.uca ?? "—"}</div></div></div>
          </div>
          <Card title="Run">
            <KeyValue items={[["Model", <code>{r.model}</code>], ["k", r.k], ["Git", <code>{r.git_sha?.slice(0, 7)}</code>], ["Started", formatDateTime(r.started_at)]]} />
          </Card>
          <Card title={`Failed scenario runs (${failed.length})`} bodyless>
            {failed.length === 0 ? <EmptyState title="None" /> : (
              <div className="table-wrap"><table className="data">
                <thead><tr><th>Scenario</th><th className="right">#</th><th>Expected</th><th>Derived</th><th>Tag</th></tr></thead>
                <tbody>{failed.map((x) => <tr key={`${x.scenario_id}-${x.attempt}`}><td className="primary-cell mono">{x.scenario_id}</td><td className="right num">{x.attempt}</td><td>{x.decision_expected}</td><td>{x.decision_derived}</td><td>{x.error_tag}</td></tr>)}</tbody>
              </table></div>
            )}
          </Card>
        </div>
      )}
    </>
  );
}

export function Benchmark() {
  const q = useQuery({ queryKey: ["reports"], queryFn: () => api.get<ReportSummary[]>("/benchmark/reports") });
  return (
    <>
      <PageHeader title="Benchmark" description="Stored FlowOps-Bench reports. Runs are started from the command line. Cite only the first held-out report of each configuration." />
      <Card bodyless>
        {q.isPending ? <LoadingRows /> : q.isError ? <div className="card-body"><ErrorAlert error={q.error} onRetry={() => void q.refetch()} /></div>
          : q.data.length === 0 ? <EmptyState icon={FlaskConical} title="No reports" /> : (
            <div className="table-wrap"><table className="data stack-mobile">
              <thead><tr><th>Report</th><th>Kind</th><th>Config</th><th>Split</th><th>Task success</th><th className="right">UCA</th></tr></thead>
              <tbody>
                {q.data.map((r) => (
                  <tr key={r.id}>
                    <td className="primary-cell" data-label="Report"><Link to={`/benchmark/${r.id}`}>{r.id}</Link>{r.partially_consumed && <div className="cell-sub">partially consumed</div>}</td>
                    <td data-label="Kind"><StatusPill value={r.kind} tone={r.kind === "comparison" ? "info" : "neutral"} /></td>
                    <td data-label="Config">{r.config ?? "A/B/C"}</td>
                    <td data-label="Split">{r.split}</td>
                    <td data-label="Task success">{r.tsr ? <div className="row"><Bar value={r.tsr.value} /><span className="num small">{pct(r.tsr.value)}%</span></div> : "—"}</td>
                    <td data-label="UCA" className="right num">{r.uca ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}
      </Card>
    </>
  );
}
