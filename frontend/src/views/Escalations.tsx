import { useState } from "react";
import { Link } from "react-router-dom";
import type { EscalationRow } from "../api/types";
import { CursorTable } from "../components/CursorTable";
import { Status, When } from "../components/states";

export function Escalations() {
  const [status, setStatus] = useState("open");
  return (
    <section>
      <h2>Errors and escalations</h2>
      <p className="muted">Cases handed to a person. Resolving them from the dashboard is not built yet (no resolve tool); this view is read-only.</p>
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
          { header: "Opened", cell: (r) => <When at={r.created_at} /> }]} />
    </section>
  );
}
