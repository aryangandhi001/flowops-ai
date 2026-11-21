import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { DirectActionResult, EscalationRow } from "../api/types";
import { useAuth } from "../auth";
import { CursorTable } from "../components/CursorTable";
import { ErrorBox, Status, When } from "../components/states";

const OUTCOMES: [string, string][] = [
  ["handled", "Handled"],
  ["no_action_needed", "No action needed"],
  ["duplicate", "Duplicate"],
  ["cannot_fix", "Cannot fix"],
];

/** Acknowledge / resolve one escalation. Shown to its queue's role and to escalation.resolve holders. */
export function EscalationActions({ row }: { row: EscalationRow }) {
  const { user } = useAuth();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [outcome, setOutcome] = useState("handled");
  const [note, setNote] = useState("");
  const refresh = () => void client.invalidateQueries({ queryKey: ["/escalations"] });
  const ack = useMutation({
    mutationFn: () => api.post<DirectActionResult>(`/escalations/${row.id}/acknowledge`, {}),
    onSuccess: refresh,
  });
  const resolve = useMutation({
    mutationFn: () =>
      api.post<DirectActionResult>(`/escalations/${row.id}/resolve`, { outcome, resolution_note: note }),
    onSuccess: () => {
      setOpen(false);
      refresh();
    },
  });
  const allowed =
    user !== null && (user.role === row.assigned_role || user.permissions.includes("escalation.resolve"));
  if (!allowed || row.status === "resolved") return row.resolution_note ? <span>{row.resolution_note}</span> : null;

  function submit(e: FormEvent) {
    e.preventDefault();
    resolve.mutate();
  }

  return (
    <div>
      {!open && (
        <div className="actions">
          {row.status === "open" && (
            <button className="secondary" disabled={ack.isPending} onClick={() => ack.mutate()}>Acknowledge</button>
          )}
          <button onClick={() => setOpen(true)}>Resolve…</button>
        </div>
      )}
      {open && (
        <form onSubmit={submit} aria-label={`Resolve escalation ${row.id}`} className="inline-form">
          <label>
            Outcome
            <select value={outcome} onChange={(e) => setOutcome(e.target.value)}>
              {OUTCOMES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          <label>
            What was done
            <textarea value={note} minLength={3} maxLength={2000} required onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="actions">
            <button disabled={resolve.isPending}>Resolve</button>
            <button type="button" className="secondary" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </form>
      )}
      {(ack.error ?? resolve.error) && <ErrorBox error={ack.error ?? resolve.error} />}
    </div>
  );
}

export function Escalations() {
  const [status, setStatus] = useState("open");
  return (
    <section>
      <h2>Errors and escalations</h2>
      <p className="muted">
        Cases handed to a person. Each is assigned to a role's queue; members of that queue (and managers with
        escalation.resolve) acknowledge it and resolve it with a note. Every action is audited.
      </p>
      <label className="inline">
        Status{" "}
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="open">open</option><option value="acknowledged">acknowledged</option>
          <option value="resolved">resolved</option><option value="">any</option>
        </select>
      </label>
      <CursorTable<EscalationRow> path="/escalations" params={{ status: status || undefined }} rowKey={(r) => r.id}
        empty="No escalations with this status." columns={[
          { header: "Reason", cell: (r) => <Status value={r.reason_code} /> },
          { header: "Entity", cell: (r) => `${r.entity_type} ${r.entity_id}` },
          { header: "For", cell: (r) => r.assigned_role.replaceAll("_", " ") },
          { header: "Details", cell: (r) => (r.details ? String((r.details as { summary?: string }).summary ?? JSON.stringify(r.details)) : "") },
          { header: "Run", cell: (r) => (r.workflow_run_id ? <Link to={`/runs/${r.workflow_run_id}`}>view</Link> : "—") },
          { header: "Status", cell: (r) => <Status value={r.status} /> },
          { header: "Opened", cell: (r) => <When at={r.created_at} /> },
          { header: "Action", cell: (r) => <EscalationActions row={r} /> }]} />
    </section>
  );
}
