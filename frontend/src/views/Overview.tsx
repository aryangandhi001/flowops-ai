import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { MetricsSummary, Page, RunSummary } from "../api/types";
import { useAuth } from "../auth";
import { Empty, ErrorBox, Loading, Status, When } from "../components/states";

type Count = MetricsSummary["runs"][number];

function total(rows: Count[], where: (r: Count) => boolean = () => true): number {
  return rows.filter(where).reduce((n, r) => n + Number(r.count ?? 0), 0);
}

function Tiles() {
  const q = useQuery({ queryKey: ["metrics"], queryFn: () => api.get<MetricsSummary>("/metrics/summary") });
  if (q.isPending) return <Loading what="Loading metrics" />;
  if (q.isError) return <ErrorBox error={q.error} />;
  const m = q.data;
  const tiles: [string, number | string][] = [
    ["Runs", total(m.runs)],
    ["Awaiting approval", total(m.runs, (r) => r.status === "awaiting_approval")],
    ["Failed runs", total(m.runs, (r) => r.status === "failed")],
    ["Pending approvals", total(m.approvals, (r) => r.status === "pending")],
    ["Open escalations", total(m.escalations_open)],
    ["Outbox pending / dead", `${total(m.outbox, (r) => r.status === "pending")} / ${total(m.outbox, (r) => r.status === "dead")}`],
    ["LLM calls (p50 ms)", `${m.llm_calls.count} (${m.llm_calls.latency_ms_p50 ?? "—"})`],
  ];
  return (
    <div className="tiles">
      {tiles.map(([label, value]) => (
        <div className="tile" key={label}><div className="tile-value">{value}</div><div className="muted">{label}</div></div>
      ))}
    </div>
  );
}

export function Overview() {
  const { user } = useAuth();
  const runs = useQuery({ queryKey: ["runs", "recent"], queryFn: () => api.get<Page<RunSummary>>("/workflow-runs?limit=10") });
  return (
    <section>
      <h2>Overview</h2>
      {user?.permissions.includes("audit.read") ? <Tiles /> : <p className="muted">Operational metrics are visible to auditors (managers and admins).</p>}
      <h3>Recent runs</h3>
      {runs.isPending ? <Loading /> : runs.isError ? <ErrorBox error={runs.error} /> : runs.data.items.length === 0 ? (
        <Empty>No runs yet. <Link to="/new">Submit a task</Link>.</Empty>
      ) : (
        <ul className="run-list">
          {runs.data.items.map((r) => (
            <li key={r.id}>
              <Link to={`/runs/${r.id}`}>{r.request_text}</Link> <Status value={r.status} /> <span className="muted">{r.system_config} · <When at={r.started_at} /></span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
