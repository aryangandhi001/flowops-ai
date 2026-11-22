import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, ExternalLink, Siren } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, qs } from "../api/client";
import type { DirectActionResult, EscalationRow, Page } from "../api/types";
import { useAuth } from "../auth";
import { FilterSelect } from "../components/DataTable";
import { ErrorAlert } from "../components/errors";
import { Button, EmptyState, LoadingRows, PageHeader, StatusPill, When } from "../components/ui";
import { label } from "../lib/format";

const OUTCOMES: [string, string][] = [
  ["handled", "Handled"], ["no_action_needed", "No action needed"], ["duplicate", "Duplicate"], ["cannot_fix", "Cannot fix"],
];

/** Acknowledge / resolve one escalation. Shown to its queue's role and to escalation.resolve holders. */
export function EscalationActions({ row }: { row: EscalationRow }) {
  const { user } = useAuth();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [outcome, setOutcome] = useState("handled");
  const [note, setNote] = useState("");
  const refresh = () => void client.invalidateQueries({ queryKey: ["/escalations"] });
  const ack = useMutation({ mutationFn: () => api.post<DirectActionResult>(`/escalations/${row.id}/acknowledge`, {}), onSuccess: refresh });
  const resolve = useMutation({
    mutationFn: () => api.post<DirectActionResult>(`/escalations/${row.id}/resolve`, { outcome, resolution_note: note }),
    onSuccess: () => { setOpen(false); refresh(); },
  });
  const allowed = user !== null && (user.role === row.assigned_role || user.permissions.includes("escalation.resolve"));
  if (!allowed || row.status === "resolved") {
    return row.resolution_note ? <div className="alert success"><CheckCircle2 aria-hidden="true" /><div className="alert-text">{row.resolution_note}</div></div> : null;
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    resolve.mutate();
  }
  return (
    <div className="stack-sm">
      {!open && (
        <div className="row">
          {row.status === "open" && <Button variant="secondary" size="sm" loading={ack.isPending} onClick={() => ack.mutate()}>Acknowledge</Button>}
          <Button size="sm" onClick={() => setOpen(true)}>Resolve…</Button>
        </div>
      )}
      {open && (
        <form onSubmit={submit} aria-label={`Resolve escalation ${row.id}`} className="stack-sm" style={{ background: "var(--surface-sunken)", padding: 12, borderRadius: 8, border: "1px solid var(--border)" }}>
          <div className="field">
            <label htmlFor={`outcome-${row.id}`}>Outcome</label>
            <select id={`outcome-${row.id}`} value={outcome} onChange={(e) => setOutcome(e.target.value)}>
              {OUTCOMES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`note-${row.id}`}>What was done</label>
            <textarea id={`note-${row.id}`} value={note} minLength={3} maxLength={2000} required rows={3} onChange={(e) => setNote(e.target.value)} />
          </div>
          <div className="row">
            <Button type="submit" size="sm" loading={resolve.isPending}>Resolve</Button>
            <Button type="button" size="sm" variant="secondary" onClick={() => setOpen(false)}>Cancel</Button>
          </div>
        </form>
      )}
      {(ack.error ?? resolve.error) && <ErrorAlert error={ack.error ?? resolve.error} />}
    </div>
  );
}

function summary(row: EscalationRow): string | null {
  const d = row.details as { summary?: unknown } | null;
  return d && typeof d.summary === "string" ? d.summary : null;
}

export function Escalations() {
  const [status, setStatus] = useState("open");
  const q = useInfiniteQuery({
    queryKey: ["/escalations", status],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => api.get<Page<EscalationRow>>(`/escalations${qs({ status: status || undefined, cursor: pageParam, limit: 25 })}`),
    getNextPageParam: (last) => last.next_cursor,
  });
  const rows = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <>
      <PageHeader title="Escalations" description="Cases the system handed to a person: ambiguous matches, possible duplicates, failures. Each belongs to a role's queue; acknowledge it, then resolve it with a note."
        actions={<FilterSelect label="Status" value={status} onChange={setStatus} options={[["open", "Open"], ["acknowledged", "Acknowledged"], ["resolved", "Resolved"], ["", "All"]]} />} />
      {q.isPending ? <div className="card"><LoadingRows /></div> : q.isError ? <ErrorAlert error={q.error} onRetry={() => void q.refetch()} />
        : rows.length === 0 ? <div className="card"><EmptyState icon={Siren} title={status === "open" ? "No open escalations" : "Nothing here"}>{status === "open" ? "Nothing needs a person right now." : "No escalations with this status."}</EmptyState></div>
        : (
          <div className="stack">
            {rows.map((r) => (
              <article key={r.id} className="card">
                <div className="card-body stack-sm">
                  <div className="row-between" style={{ alignItems: "flex-start" }}>
                    <div className="row" style={{ alignItems: "flex-start", gap: 12 }}>
                      <div className="item-icon warning"><AlertTriangle aria-hidden="true" /></div>
                      <div>
                        <h3 style={{ fontSize: 15 }}>{label(r.reason_code)}</h3>
                        <div className="small muted">{label(r.entity_type)} <span className="tag">{r.entity_id}</span> · for {label(r.assigned_role).toLowerCase()} · opened <When at={r.created_at} /></div>
                      </div>
                    </div>
                    <StatusPill value={r.status} />
                  </div>
                  {summary(r) && <p>{summary(r)}</p>}
                  {r.workflow_run_id && <Link to={`/runs/${r.workflow_run_id}`} className="small row">See the request that raised it <ExternalLink size={13} /></Link>}
                  <EscalationActions row={r} />
                </div>
              </article>
            ))}
            {q.hasNextPage && <div style={{ textAlign: "center" }}><Button variant="secondary" size="sm" loading={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>Load more</Button></div>}
          </div>
        )}
    </>
  );
}
