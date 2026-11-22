import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { RunSummary } from "../api/types";
import { DataTable, FilterSelect } from "../components/DataTable";
import { ButtonLink, PageHeader, StatusPill, When } from "../components/ui";
import { label } from "../lib/format";
import { runTitle } from "./Overview";

const STATUSES: [string, string][] = [["", "All outcomes"], ["completed", "Completed"], ["awaiting_approval", "Awaiting approval"],
  ["needs_clarification", "Needs clarification"], ["escalated", "Escalated"], ["rejected", "Rejected"], ["failed", "Failed"]];

export function Runs() {
  const navigate = useNavigate();
  const [status, setStatus] = useState("");
  return (
    <>
      <PageHeader title="Activity" description="Every request and form action, with what was checked and what changed. Managers and auditors see everyone's; others see their own."
        actions={<ButtonLink to="/tasks" variant="primary">New task</ButtonLink>} />
      <DataTable<RunSummary>
        label="Activity" path="/workflow-runs" params={{ status: status || undefined }} rowKey={(r) => r.id}
        onRowClick={(r) => navigate(`/runs/${r.id}`)}
        filters={<FilterSelect label="Outcome" value={status} onChange={setStatus} options={STATUSES} />}
        emptyTitle="No activity yet" empty="Requests and form actions appear here."
        columns={[
          { header: "Request", primary: true, cell: (r) => <><div className="truncate" style={{ maxWidth: 520 }}>{runTitle(r)}</div>{r.error_code && <div className="cell-sub">{label(r.error_code)}</div>}</> },
          { header: "Outcome", cell: (r) => <StatusPill value={r.status} /> },
          { header: "Handled by", cell: (r) => label(r.system_config) },
          { header: "Area", cell: (r) => label(r.workflow_type) },
          { header: "Started", cell: (r) => <When at={r.started_at} /> },
        ]}
      />
    </>
  );
}
