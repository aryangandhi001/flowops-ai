import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, Check, CircleDot, Clock, Landmark, ShieldCheck, ShieldX, Wrench, X } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { RunDetail, StepView, ToolExecutionView } from "../api/types";
import { PageError } from "../components/errors";
import { Card, KeyValue, LoadingRows, Money, PageHeader, StatusPill, When } from "../components/ui";
import { codeName, formatDateTime, label, moneyInText, policyName, stepName, toneOf } from "../lib/format";

type PolicyRef = { key: string; version: number };

function policyRefs(t: ToolExecutionView): PolicyRef[] {
  const refs = (t.policy as { policy_refs?: unknown } | null)?.policy_refs;
  return Array.isArray(refs) ? (refs as PolicyRef[]) : [];
}

const MONEY_TEXT = new Set(["summary", "reason", "explanation"]);

const isEmpty = (v: unknown) => v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0)
  || (typeof v === "object" && v !== null && !Array.isArray(v) && Object.keys(v).length === 0);

function show(v: unknown, key = ""): string {
  if (typeof v === "string") return MONEY_TEXT.has(key) ? moneyInText(v) : v;
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (Array.isArray(v)) return v.map((x) => show(x)).join(", ");
  return JSON.stringify(v);
}

/** The facts a step recorded that carry information (no null / [] noise), as readable chips. */
function Highlights({ data }: { data: Record<string, unknown> | null | undefined }) {
  const entries = Object.entries(data ?? {}).filter(([, v]) => !isEmpty(v)).slice(0, 6);
  if (!entries.length) return null;
  return (
    <div className="chips" style={{ marginTop: 6 }}>
      {entries.map(([k, v]) => <span className="chip" key={k}><span className="muted">{label(k)}:</span> {show(v, k).slice(0, 90)}</span>)}
    </div>
  );
}

/** Everything a step recorded, as text. Model output is never rendered as HTML. */
function Facts({ data }: { data: Record<string, unknown> | null | undefined }) {
  if (!data || Object.keys(data).length === 0) return null;
  return (
    <details className="tech">
      <summary>Technical details</summary>
      <dl className="facts">
        {Object.entries(data).map(([k, v]) => (
          <div key={k}><dt>{k}</dt><dd>{typeof v === "string" ? v : JSON.stringify(v)}</dd></div>
        ))}
      </dl>
    </details>
  );
}

function verification(steps: StepView[]): { verified: boolean; problems: string[] } | null {
  const v = steps.find((s) => s.node === "verify")?.output as { verified?: boolean; problems?: string[] } | null | undefined;
  return v && typeof v.verified === "boolean" ? { verified: v.verified, problems: v.problems ?? [] } : null;
}

function dotFor(status: string) {
  const tone = toneOf(status);
  const Icon = tone === "success" ? Check : tone === "danger" ? X : tone === "warning" ? Clock : CircleDot;
  return <div className={`tl-dot ${tone === "neutral" || tone === "info" ? "" : tone}`}><Icon aria-hidden="true" /></div>;
}

function duration(run: RunDetail): string | null {
  if (!run.finished_at) return null;
  const ms = new Date(run.finished_at).getTime() - new Date(run.started_at).getTime();
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function RunTimelineView({ run }: { run: RunDetail }) {
  const outcome = (run.outcome ?? {}) as { summary?: string; explanation?: string; explanation_source?: string; decision?: string;
    awaiting_payout?: boolean; refund_number?: string; result?: { awaiting_payout?: boolean; refund_number?: string } | null };
  const waiting = outcome.awaiting_payout || outcome.result?.awaiting_payout
    ? outcome.refund_number ?? outcome.result?.refund_number : undefined;
  const verified = verification(run.steps);
  const direct = run.system_config === "direct";
  return (
    <>
      <PageHeader
        breadcrumb={<><Link to="/runs"><ArrowLeft size={14} style={{ verticalAlign: -2 }} /> Activity</Link></>}
        title={direct ? label(run.request_text) : run.intent ? label(run.intent) : "Request"}
        description={<span className="row"><StatusPill value={run.status} /> <span>{label(run.system_config)} · started <When at={run.started_at} /></span></span>}
      />
      <div className="grid-2" style={{ gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1fr)", alignItems: "start" }}>
        <div className="stack">
          {!direct && <blockquote className="quote-block" style={{ margin: 0 }}>“{run.request_text}”</blockquote>}

          <Card title="Result">
            <div className="stack-sm">
              {verified && (
                <div className={`alert ${verified.verified ? "success" : "danger"}`}>
                  {verified.verified ? <ShieldCheck aria-hidden="true" /> : <ShieldX aria-hidden="true" />}
                  <div className="alert-title">{verified.verified ? "Verified against the database" : `Verification failed: ${verified.problems.join("; ")}`}</div>
                </div>
              )}
              {run.error_code && (
                <div className="alert warning"><AlertTriangle aria-hidden="true" /><div><div className="alert-title">Stopped: {codeName(run.error_code)}</div><div className="alert-meta">Reference: {run.error_code}</div></div></div>
              )}
              {waiting && (
                <div className="alert info">
                  <Landmark aria-hidden="true" />
                  <div>
                    <div className="alert-title">Approved; waiting for the bank payout</div>
                    <div className="alert-text">Finance pays {waiting} from the bank and records the bank reference; that completes the refund{outcome.awaiting_payout ? " and closes the ticket" : ""}. <Link to={`/finance?tab=refunds&open=${waiting}`}>Open the refund</Link></div>
                  </div>
                </div>
              )}
              {outcome.summary ? <p style={{ fontSize: 15 }}>{moneyInText(outcome.summary)}</p> : <p className="muted">No outcome yet.</p>}
              {outcome.explanation && outcome.explanation !== outcome.summary && (
                <p className="muted">{outcome.explanation} <span className="subtle small">({outcome.explanation_source})</span></p>
              )}
            </div>
          </Card>

          <Card title="Steps" hint="What happened, in order">
            <ol className="timeline">
              {run.steps.map((s) => (
                <li key={s.seq}>
                  {dotFor(s.status)}
                  <div>
                    <div className="tl-title">
                      {stepName(s.node)} <span className="tag">{s.node}</span>
                      <span className="tl-meta">{s.duration_ms ?? "—"} ms</span>
                    </div>
                    <Highlights data={s.output} />
                    <Facts data={s.output} />
                  </div>
                </li>
              ))}
            </ol>
          </Card>

          <Card title="Tool executions" hint="Every change goes through these checks: role, policy, approval, verification" bodyless>
            {run.tool_executions.length === 0 ? <p className="card-body muted">No action was taken.</p> : (
              <ul className="list">
                {run.tool_executions.map((t) => (
                  <li key={t.id} className="list-item">
                    <div className={`item-icon ${toneOf(t.status) === "success" ? "success" : toneOf(t.status) === "danger" ? "danger" : "warning"}`}><Wrench aria-hidden="true" /></div>
                    <div className="grow">
                      <div className="title row">{stepName(t.tool)} <span className="tag">{t.tool}</span></div>
                      <div className="meta row" style={{ marginTop: 4 }}>
                        {policyRefs(t).map((p) => <span className="chip" key={p.key} title={`Policy applied: ${p.key}@${p.version}`}>{policyName(`${p.key}@${p.version}`)}</span>)}
                        {t.error_code && t.error_code.toLowerCase() !== t.status && <span className="chip" title={t.error_code}>{codeName(t.error_code)}</span>}
                      </div>
                    </div>
                    <StatusPill value={t.status} />
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <div className="stack">
          <Card title="Details">
            <KeyValue items={[
              ["Status", <StatusPill value={run.status} />],
              ["Handled by", label(run.system_config)],
              ["Workflow", label(run.workflow_type)],
              ["Intent", run.intent ? label(run.intent) : "—"],
              ["Started", formatDateTime(run.started_at)],
              ["Duration", duration(run) ?? "—"],
              ["Reference", <span className="mono small">{run.id.slice(0, 8)}</span>],
            ]} />
          </Card>
          {run.approvals.length > 0 && (
            <Card title="Approvals" bodyless>
              <ul className="list">
                {run.approvals.map((a) => (
                  <li key={a.id} className="list-item">
                    <div className="grow"><div className="title">{label(a.action_type)}</div><div className="meta"><Money value={a.amount} /></div></div>
                    <StatusPill value={a.status} />
                    {a.status === "pending" && <Link to="/approvals" className="small">Open</Link>}
                  </li>
                ))}
              </ul>
            </Card>
          )}
          {run.escalations.length > 0 && (
            <Card title="Escalations" bodyless>
              <ul className="list">
                {run.escalations.map((e) => (
                  <li key={e.id} className="list-item">
                    <div className="grow"><div className="title">{label(e.reason_code)}</div><div className="meta">For {label(e.assigned_role)}</div></div>
                    <StatusPill value={e.status} />
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}

export function RunTimeline() {
  const { runId = "" } = useParams();
  const q = useQuery({ queryKey: ["run", runId], queryFn: () => api.get<RunDetail>(`/workflow-runs/${runId}`) });
  if (q.isPending) return <LoadingRows rows={8} label="Loading the record" />;
  if (q.isError) return <PageError error={q.error} onRetry={() => void q.refetch()} what="Record" />;
  return <RunTimelineView run={q.data} />;
}
