import { useState } from "react";
import { Link } from "react-router-dom";
import type { RunSummary } from "../api/types";
import { CursorTable } from "../components/CursorTable";
import { Status, When } from "../components/states";

const STATUSES = ["", "completed", "awaiting_approval", "needs_clarification", "escalated", "rejected", "failed", "cancelled"];

export function Runs() {
  const [status, setStatus] = useState("");
  return (
    <section>
      <h2>Workflow runs</h2>
      <label className="inline">
        Status{" "}
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          {STATUSES.map((s) => <option key={s} value={s}>{s || "any"}</option>)}
        </select>
      </label>
      <CursorTable<RunSummary>
        path="/workflow-runs"
        params={{ status: status || undefined }}
        rowKey={(r) => r.id}
        empty="No runs match."
        columns={[
          { header: "Request", cell: (r) => <Link to={`/runs/${r.id}`}>{r.request_text}</Link> },
          { header: "Status", cell: (r) => <Status value={r.status} /> },
          { header: "Config", cell: (r) => r.system_config },
          { header: "Workflow", cell: (r) => r.workflow_type ?? "—" },
          { header: "Error", cell: (r) => r.error_code ?? "" },
          { header: "Started", cell: (r) => <When at={r.started_at} /> },
        ]}
      />
    </section>
  );
}
