import { useMutation } from "@tanstack/react-query";
import { ShieldCheck, ShieldX } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { AuditRow, ChainReport } from "../api/types";
import { DataTable, useDebounced } from "../components/DataTable";
import { ErrorAlert } from "../components/errors";
import { Button, Card, PageHeader, StatusPill, When } from "../components/ui";
import { label, stepName } from "../lib/format";

const RECORD_TYPES = ["support_ticket", "refund_request", "credit_note", "payment", "invoice", "order", "quote", "opportunity", "lead",
  "approval_request", "escalation", "product", "company", "contact", "customer", "import", "user"];

const isUuid = (s: string) => /^[0-9a-f]{8}-[0-9a-f]{4}-/i.test(s);

export function Audit() {
  const [entityType, setEntityType] = useState("");
  const [entityId, setEntityId] = useState("");
  const type = useDebounced(entityType.trim());
  const id = useDebounced(entityId.trim());
  const verify = useMutation({ mutationFn: () => api.get<ChainReport>("/audit-logs/verify") });
  return (
    <>
      <PageHeader title="Audit log" description="Every change, sign-in and decision, in order. Each entry is chained to the one before it, so an edited or deleted entry is detected."
        actions={<Button variant="secondary" icon={ShieldCheck} loading={verify.isPending} onClick={() => verify.mutate()}>{verify.isPending ? "Verifying…" : "Verify the chain"}</Button>} />
      {verify.data && (
        <div className={`alert ${verify.data.valid ? "success" : "danger"}`} role="status" style={{ marginBottom: 16 }}>
          {verify.data.valid ? <ShieldCheck aria-hidden="true" /> : <ShieldX aria-hidden="true" />}
          <div>
            <div className="alert-title">{verify.data.valid ? `Chain intact (${verify.data.rows_checked} rows)` : `Broken at row ${verify.data.first_bad_id}: ${verify.data.reason}`}</div>
            <div className="alert-text">Tamper-evident, not tamper-proof: someone with full database access could rewrite the whole chain. Off-server backups keep an independent copy.</div>
          </div>
        </div>
      )}
      {verify.isError && <div style={{ marginBottom: 16 }}><ErrorAlert error={verify.error} /></div>}
      <DataTable<AuditRow> label="Audit entries" path="/audit-logs" params={{ entity_type: type || undefined, entity_id: id || undefined }} rowKey={(r) => r.id}
        filters={<>
          <select className="select" style={{ maxWidth: 200, height: 32 }} value={entityType} onChange={(e) => setEntityType(e.target.value)} aria-label="Record type">
            <option value="">All records</option>
            {RECORD_TYPES.map((t) => <option key={t} value={t}>{label(t)}</option>)}
          </select>
          {entityType && <input className="input" style={{ maxWidth: 150, height: 32 }} placeholder="Internal id" value={entityId} onChange={(e) => setEntityId(e.target.value)} aria-label="Record id" />}
        </>}
        emptyTitle="No audit entries" empty="Entries appear as soon as anything changes."
        columns={[
          { header: "#", cell: (r) => <span className="num subtle">{r.id}</span> },
          { header: "Action", primary: true, cell: (r) => <div><div>{r.action.startsWith("tool.") ? stepName(r.action.slice(5)) : label(r.action)}</div><div className="cell-sub mono">{r.action}</div></div> },
          { header: "Record", cell: (r) => <div><div>{r.record_label ?? (r.entity_id && !isUuid(r.entity_id) ? `${label(r.entity_type)} ${r.entity_id}` : label(r.entity_type))}</div>{r.record_label && <div className="cell-sub">{label(r.entity_type)}</div>}</div> },
          { header: "Outcome", cell: (r) => <StatusPill value={r.outcome} /> },
          { header: "By", cell: (r) => r.actor_name ?? (r.actor_user_id ? `User #${r.actor_user_id}` : label(r.actor_type)) },
          { header: "When", cell: (r) => <When at={r.occurred_at} /> },
          { header: "", cell: (r) => (r.run_id ? <Link to={`/runs/${r.run_id}`} onClick={(e) => e.stopPropagation()}>Details</Link> : null) },
        ]} />
      <Card className="hint-card" title="What is recorded">
        <p className="muted small">The tool or event, the record it touched, the outcome, the policy versions applied and whether an approval was needed. Personal data (emails, phone numbers) is masked in the stored arguments.</p>
      </Card>
    </>
  );
}
