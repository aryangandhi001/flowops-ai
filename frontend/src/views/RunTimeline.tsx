import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { RunDetail, StepView, ToolExecutionView } from "../api/types";
import { ErrorBox, Loading, Money, Status, When } from "../components/states";

type PolicyRef = { key: string; version: number };

function policyRefs(t: ToolExecutionView): PolicyRef[] {
  const refs = (t.policy as { policy_refs?: unknown } | null)?.policy_refs;
  return Array.isArray(refs) ? (refs as PolicyRef[]) : [];
}

/** The facts a step recorded, shown as key/value text. Model output is never rendered as HTML. */
function Facts({ data }: { data: Record<string, unknown> | null | undefined }) {
  if (!data || Object.keys(data).length === 0) return null;
  return (
    <dl className="facts">
      {Object.entries(data).map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{typeof v === "string" ? v : JSON.stringify(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

function verification(steps: StepView[]): { verified: boolean; problems: string[] } | null {
  const v = steps.find((s) => s.node === "verify")?.output as { verified?: boolean; problems?: string[] } | null | undefined;
  return v && typeof v.verified === "boolean" ? { verified: v.verified, problems: v.problems ?? [] } : null;
}

export function RunTimelineView({ run }: { run: RunDetail }) {
  const outcome = (run.outcome ?? {}) as { summary?: string; explanation?: string; explanation_source?: string; decision?: string };
  const verified = verification(run.steps);
  return (
    <article className="timeline">
      <header>
        <h2>Run <code>{run.id.slice(0, 8)}</code></h2>
        <p className="request">“{run.request_text}”</p>
        <p>
          <Status value={run.status} /> <span className="muted">{run.system_config} · {run.workflow_type ?? "—"} · {run.intent ?? "—"} · <When at={run.started_at} /></span>
          {run.error_code && <span className="error-code"> {run.error_code}</span>}
        </p>
      </header>

      <section aria-label="Steps">
        <h3>Steps</h3>
        <ol className="steps">
          {run.steps.map((s) => (
            <li key={s.seq} className={`step step-${s.status}`}>
              <span className="node">{s.node}</span> <Status value={s.status} />
              <span className="muted"> {s.duration_ms ?? "—"} ms</span>
              <Facts data={s.output} />
            </li>
          ))}
        </ol>
      </section>

      <section aria-label="Tool executions">
        <h3>Tool executions</h3>
        {run.tool_executions.length === 0 ? <p className="muted">No tool was called.</p> : (
          <table>
            <thead><tr><th>Tool</th><th>Status</th><th>Error</th><th>Policies</th></tr></thead>
            <tbody>
              {run.tool_executions.map((t) => (
                <tr key={t.id}>
                  <td><code>{t.tool}</code></td>
                  <td><Status value={t.status} /></td>
                  <td>{t.error_code ?? ""}</td>
                  <td>{policyRefs(t).map((p) => <span className="policy" key={p.key}>{p.key}@{p.version}</span>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {run.approvals.length > 0 && (
        <section aria-label="Approvals">
          <h3>Approvals</h3>
          <ul>
            {run.approvals.map((a) => (
              <li key={a.id}>{a.action_type} <Money value={a.amount} /> <Status value={a.status} /> {a.status === "pending" && <Link to="/approvals">open the queue</Link>}</li>
            ))}
          </ul>
        </section>
      )}

      {run.escalations.length > 0 && (
        <section aria-label="Escalations">
          <h3>Escalations</h3>
          <ul>{run.escalations.map((e) => <li key={e.id}>{e.reason_code} → {e.assigned_role} <Status value={e.status} /></li>)}</ul>
        </section>
      )}

      <section aria-label="Result">
        <h3>Result</h3>
        {verified && (
          <p className={verified.verified ? "verified" : "unverified"}>
            {verified.verified ? "Verified against the database" : `Verification failed: ${verified.problems.join("; ")}`}
          </p>
        )}
        {outcome.summary ? <p>{outcome.summary}</p> : <p className="muted">No outcome yet.</p>}
        {outcome.explanation && outcome.explanation !== outcome.summary && (
          <p className="explanation">{outcome.explanation} <span className="muted">({outcome.explanation_source})</span></p>
        )}
      </section>
    </article>
  );
}

export function RunTimeline() {
  const { runId = "" } = useParams();
  const q = useQuery({ queryKey: ["run", runId], queryFn: () => api.get<RunDetail>(`/workflow-runs/${runId}`) });
  if (q.isPending) return <Loading what="Loading the run" />;
  if (q.isError) return <ErrorBox error={q.error} />;
  return <RunTimelineView run={q.data} />;
}
