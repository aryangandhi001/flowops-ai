import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { ReportDetail, ReportSummary } from "../api/types";
import { Empty, ErrorBox, Loading } from "../components/states";

type Pair = { first: string; second: string; both: number; neither: number; first_only: number; second_only: number; mcnemar_p: number; pass_at_1_diff: number; pass_at_1_diff_95: [number, number] };
type ComparisonConfig = { config: string; report: string; tsr: string; pvr: string; uca: number; k: number; partially_consumed: boolean };

const pct = (x: number) => `${(x * 100).toFixed(1)}`;

function Comparison({ data }: { data: Record<string, unknown> }) {
  const configs = data.configs as ComparisonConfig[];
  const pairs = data.pairs as Pair[];
  return (
    <>
      <table>
        <thead><tr><th>Config</th><th>TSR</th><th>Policy violations</th><th>Unauthorized actions</th><th>k</th></tr></thead>
        <tbody>{configs.map((c) => <tr key={c.config}><td>{c.config}</td><td>{c.tsr}</td><td>{c.pvr}</td><td>{c.uca}</td><td>{c.k}</td></tr>)}</tbody>
      </table>
      <table>
        <thead><tr><th>Pair</th><th>Both</th><th>First only</th><th>Second only</th><th>Neither</th><th>McNemar p</th><th>Δ pass@1 [95 %]</th></tr></thead>
        <tbody>
          {pairs.map((p) => (
            <tr key={`${p.first}${p.second}`}>
              <td>{p.first} vs {p.second}</td><td>{p.both}</td><td>{p.first_only}</td><td>{p.second_only}</td><td>{p.neither}</td>
              <td>{p.mcnemar_p < 0.0001 ? "< 0.0001" : p.mcnemar_p.toFixed(4)}</td>
              <td>{pct(p.pass_at_1_diff)} [{pct(p.pass_at_1_diff_95[0])}, {pct(p.pass_at_1_diff_95[1])}]</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

export function BenchmarkReport() {
  const { reportId = "" } = useParams();
  const q = useQuery({ queryKey: ["report", reportId], queryFn: () => api.get<ReportDetail>(`/benchmark/reports/${reportId}`) });
  if (q.isPending) return <Loading what="Loading the report" />;
  if (q.isError) return <ErrorBox error={q.error} />;
  const r = q.data;
  const failed = r.runs.filter((x) => !x.success);
  return (
    <section>
      <p><Link to="/benchmark">← all reports</Link></p>
      <h2>{r.id}</h2>
      {r.partially_consumed && <p className="warning">Partially consumed held-out report: not a generalisation result.</p>}
      {r.comparison ? <Comparison data={r.comparison} /> : (
        <>
          <p>Config {r.config} · {r.split} · model <code>{r.model}</code> · k = {r.k} · git <code>{r.git_sha?.slice(0, 7)}</code></p>
          <p>Task success <strong>{r.tsr?.text}</strong> · policy violations {r.pvr?.text} · unauthorized critical actions {r.uca}</p>
          <h3>Failed scenario-runs ({failed.length})</h3>
          {failed.length === 0 ? <Empty>None.</Empty> : (
            <table>
              <thead><tr><th>Scenario</th><th>#</th><th>Expected</th><th>Derived</th><th>Tag</th></tr></thead>
              <tbody>{failed.map((x) => <tr key={`${x.scenario_id}-${x.attempt}`}><td>{x.scenario_id}</td><td>{x.attempt}</td><td>{x.decision_expected}</td><td>{x.decision_derived}</td><td>{x.error_tag}</td></tr>)}</tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
}

export function Benchmark() {
  const q = useQuery({ queryKey: ["reports"], queryFn: () => api.get<ReportSummary[]>("/benchmark/reports") });
  return (
    <section>
      <h2>Benchmark reports</h2>
      <p className="muted">Stored FlowOps-Bench reports. Runs are started from the CLI only. Cite only the first held-out report of each configuration.</p>
      {q.isPending ? <Loading /> : q.isError ? <ErrorBox error={q.error} /> : q.data.length === 0 ? <Empty>No reports.</Empty> : (
        <table>
          <thead><tr><th>Report</th><th>Kind</th><th>Config</th><th>Split</th><th>Model</th><th>TSR</th><th>UCA</th></tr></thead>
          <tbody>
            {q.data.map((r) => (
              <tr key={r.id} className={r.partially_consumed ? "consumed" : ""}>
                <td><Link to={`/benchmark/${r.id}`}>{r.id}</Link>{r.partially_consumed && " (partially consumed)"}</td>
                <td>{r.kind}</td><td>{r.config ?? "A/B/C"}</td><td>{r.split}</td><td>{r.model ?? ""}</td><td>{r.tsr?.text ?? ""}</td><td>{r.uca ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
