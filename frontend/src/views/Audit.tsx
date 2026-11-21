import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { AuditRow, ChainReport } from "../api/types";
import { CursorTable } from "../components/CursorTable";
import { ErrorBox, Status, When } from "../components/states";

export function Audit() {
  const [entityType, setEntityType] = useState("");
  const [entityId, setEntityId] = useState("");
  const verify = useMutation({ mutationFn: () => api.get<ChainReport>("/audit-logs/verify") });
  return (
    <section>
      <h2>Audit log</h2>
      <div className="verify">
        <button onClick={() => verify.mutate()} disabled={verify.isPending}>{verify.isPending ? "Verifying…" : "Verify hash chain"}</button>
        {verify.data && (
          <span role="status" className={verify.data.valid ? "verified" : "unverified"}>
            {verify.data.valid ? `Chain intact (${verify.data.rows_checked} rows)` : `Broken at row ${verify.data.first_bad_id}: ${verify.data.reason}`}
          </span>
        )}
        {verify.isError && <ErrorBox error={verify.error} />}
      </div>
      <p className="muted">Tamper-evident, not tamper-proof: a superuser could rewrite the whole chain.</p>
      <div className="filters">
        <input placeholder="entity type (e.g. refund_request)" value={entityType} onChange={(e) => setEntityType(e.target.value)} aria-label="Entity type" />
        <input placeholder="entity id" value={entityId} onChange={(e) => setEntityId(e.target.value)} aria-label="Entity id" />
      </div>
      <CursorTable<AuditRow> path="/audit-logs" params={{ entity_type: entityType || undefined, entity_id: entityId || undefined }}
        rowKey={(r) => r.id} columns={[
          { header: "#", cell: (r) => r.id }, { header: "When", cell: (r) => <When at={r.occurred_at} /> },
          { header: "Action", cell: (r) => <code>{r.action}</code> }, { header: "Entity", cell: (r) => `${r.entity_type} ${r.entity_id ?? ""}` },
          { header: "Outcome", cell: (r) => <Status value={r.outcome} /> },
          { header: "Approval", cell: (r) => (r.approval_required ? "required" : "") },
          { header: "Actor", cell: (r) => `${r.actor_type}${r.actor_user_id ? ` #${r.actor_user_id}` : ""}` },
          { header: "Run", cell: (r) => (r.run_id ? <Link to={`/runs/${r.run_id}`}>view</Link> : "—") }]} />
    </section>
  );
}
