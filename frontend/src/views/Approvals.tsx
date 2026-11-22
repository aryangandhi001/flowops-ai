import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, CheckCircle2, ClipboardCheck, ExternalLink, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { ApprovalView, DecisionResult } from "../api/types";
import { ErrorAlert } from "../components/errors";
import { Avatar, Button, EmptyState, LoadingRows, Money, PageHeader, StatusPill, When } from "../components/ui";
import { label, moneyInText, policyName } from "../lib/format";

type PolicyRef = { key: string; version: number };

const sentence = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

export function ApprovalCard({ approval }: { approval: ApprovalView }) {
  const client = useQueryClient();
  const [note, setNote] = useState("");
  const decide = useMutation({
    mutationFn: (decision: "approve" | "reject") =>
      api.post<DecisionResult>(`/approvals/${approval.id}/decision`, { decision, note: note || null }),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["approvals"] }),
  });
  const done = decide.data;
  const refs = (Array.isArray(approval.policy_refs) ? approval.policy_refs : []) as PolicyRef[];
  return (
    <article className="card">
      <div className="card-body stack">
        <div className="row-between" style={{ alignItems: "flex-start" }}>
          <div>
            <div className="row">
              <StatusPill value={approval.action_type} tone="info" />
              <span className="small muted">expires <When at={approval.expires_at} /></span>
            </div>
            <h2 style={{ marginTop: 8 }}>{approval.subject ?? `${label(approval.entity_type)} ${approval.entity_id}`}</h2>
          </div>
          {approval.amount && <Money value={approval.amount} className="amount-lg" />}
        </div>
        {approval.reason && <p className="muted">{sentence(moneyInText(approval.reason))}</p>}
        <div className="row small muted" style={{ gap: 16 }}>
          <span className="row"><Avatar name={approval.requested_by_name ?? "Workflow"} /> Requested by {approval.requested_by_name ?? "an automated workflow"}</span>
          <span>Needs {label(approval.required_role).toLowerCase()}</span>
          {approval.requested_by_run_id && <Link to={`/runs/${approval.requested_by_run_id}`} className="row">See the request <ExternalLink size={13} /></Link>}
        </div>
        {refs.length > 0 && <div className="row small muted" style={{ gap: 6 }}>Policy: {refs.map((p) => <span key={p.key} className="chip" title={`${p.key}@${p.version}`}>{policyName(`${p.key}@${p.version}`)}</span>)}</div>}
        {done ? (
          <div className={`alert ${done.status === "approved" ? "success" : "warning"}`} role="status">
            <CheckCircle2 aria-hidden="true" />
            <div className="alert-title">
              {done.status === "approved" ? "Approved" : "Rejected"}
              {done.run && <> · the request is now <StatusPill value={done.run.status} /> (<Link to={`/runs/${done.run.id}`}>view</Link>)</>}
            </div>
          </div>
        ) : (
          <div className="row" style={{ alignItems: "flex-end" }}>
            <div className="field" style={{ flex: 1, minWidth: 220 }}>
              <label htmlFor={`note-${approval.id}`}>Note</label>
              <input id={`note-${approval.id}`} placeholder="Optional: why you decided this way" value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} />
            </div>
            <Button variant="success" icon={Check} onClick={() => decide.mutate("approve")} disabled={decide.isPending}>Approve</Button>
            <Button variant="secondary" icon={X} onClick={() => decide.mutate("reject")} disabled={decide.isPending}>Reject</Button>
          </div>
        )}
        {decide.isError && <ErrorAlert error={decide.error} />}
      </div>
    </article>
  );
}

export function Approvals() {
  const q = useQuery({ queryKey: ["approvals"], queryFn: () => api.get<ApprovalView[]>("/approvals?status=pending") });
  return (
    <>
      <PageHeader title="Approvals" description="Requests above your company's limits, waiting for your role. You can't approve your own request; every decision is recorded." />
      {q.isPending ? <div className="card"><LoadingRows rows={4} /></div>
        : q.isError ? <ErrorAlert error={q.error} onRetry={() => void q.refetch()} />
        : q.data.length === 0 ? (
          <div className="card"><EmptyState icon={ClipboardCheck} title="No pending approvals">Nothing is waiting for your role right now.</EmptyState></div>
        ) : (
          <div className="stack">{q.data.map((a) => <ApprovalCard key={a.id} approval={a} />)}</div>
        )}
    </>
  );
}
