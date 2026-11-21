import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { ApprovalView, DecisionResult } from "../api/types";
import { Empty, ErrorBox, Loading, Money, Status, When } from "../components/states";

export function ApprovalCard({ approval }: { approval: ApprovalView }) {
  const client = useQueryClient();
  const [note, setNote] = useState("");
  const decide = useMutation({
    mutationFn: (decision: "approve" | "reject") =>
      api.post<DecisionResult>(`/approvals/${approval.id}/decision`, { decision, note: note || null }),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["approvals"] }),
  });
  const done = decide.data;
  return (
    <article className="card">
      <header>
        <strong>{approval.action_type}</strong> <Money value={approval.amount} /> <Status value={approval.status} />
      </header>
      <p>{approval.reason}</p>
      <p className="muted">
        Needs {approval.required_role.replaceAll("_", " ")} · expires <When at={approval.expires_at} />
        {approval.requested_by_run_id && <> · <Link to={`/runs/${approval.requested_by_run_id}`}>requesting run</Link></>}
      </p>
      {done ? (
        <p className="decided" role="status">
          {done.status === "approved" ? "Approved" : "Rejected"}
          {done.run && <> · run is now <Status value={done.run.status} /> (<Link to={`/runs/${done.run.id}`}>view</Link>)</>}
        </p>
      ) : (
        <div className="actions">
          <input placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Note" />
          <button onClick={() => decide.mutate("approve")} disabled={decide.isPending}>Approve</button>
          <button className="danger" onClick={() => decide.mutate("reject")} disabled={decide.isPending}>Reject</button>
        </div>
      )}
      {decide.isError && <ErrorBox error={decide.error} />}
    </article>
  );
}

export function Approvals() {
  const q = useQuery({ queryKey: ["approvals"], queryFn: () => api.get<ApprovalView[]>("/approvals?status=pending") });
  return (
    <section>
      <h2>Approval queue</h2>
      <p className="muted">Only approvals your role may decide. You cannot approve your own request.</p>
      {q.isPending ? <Loading /> : q.isError ? <ErrorBox error={q.error} /> : q.data.length === 0 ? (
        <Empty>No pending approvals for your role.</Empty>
      ) : (
        q.data.map((a) => <ApprovalCard key={a.id} approval={a} />)
      )}
    </section>
  );
}
