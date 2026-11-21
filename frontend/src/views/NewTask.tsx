import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { DirectActionResult, RunSummary } from "../api/types";
import { ErrorBox, Status } from "../components/states";

/** Free text: a workflow run. Config B is benchmark-only (04 §2.2), so the UI offers A and C. */
function FreeText() {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [config, setConfig] = useState<"flowops" | "deterministic">("flowops");
  const submit = useMutation({
    mutationFn: () => api.post<RunSummary>("/workflow-runs", { request_text: text, system_config: config }),
    onSuccess: (run) => navigate(`/runs/${run.id}`),
  });
  return (
    <form onSubmit={(e: FormEvent) => { e.preventDefault(); submit.mutate(); }}>
      <label>
        Request
        <textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} required maxLength={4000}
          placeholder="e.g. Orion Logistics says one scanner on ORD-1005 arrived cracked; they want a refund." />
      </label>
      <label className="inline">
        Configuration{" "}
        <select value={config} onChange={(e) => setConfig(e.target.value as typeof config)}>
          <option value="flowops">C: FlowOps (LLM inside the controlled workflow)</option>
          <option value="deterministic">A: rules only (no LLM)</option>
        </select>
      </label>
      <button disabled={submit.isPending}>{submit.isPending ? "Running…" : "Submit"}</button>
      {submit.isError && <ErrorBox error={submit.error} />}
    </form>
  );
}

type Field = { name: string; label: string; type?: string; options?: string[]; optional?: boolean };
type Action = { title: string; path: string; fields: Field[]; permission: string };

const ACTIONS: Action[] = [
  { title: "Open a support ticket", path: "/support/tickets", permission: "ticket.create", fields: [
    { name: "channel", label: "Channel", options: ["email", "portal", "phone", "api"] },
    { name: "subject", label: "Subject" }, { name: "description", label: "Description" },
    { name: "customer_number", label: "Customer number", optional: true },
    { name: "order_number", label: "Order number", optional: true }] },
  { title: "Request a refund", path: "/finance/refunds", permission: "refund.request", fields: [
    { name: "invoice_number", label: "Invoice number" }, { name: "amount", label: "Amount (₹)" },
    { name: "reason_code", label: "Reason code", options: ["damaged_item", "wrong_item", "missing_item", "goodwill"] },
    { name: "ticket_number", label: "Ticket number", optional: true }] },
  { title: "Record a payment", path: "/finance/payments", permission: "payment.record", fields: [
    { name: "payment_reference", label: "Bank reference" }, { name: "amount", label: "Amount (₹)" },
    { name: "received_at", label: "Received at", type: "datetime-local" }, { name: "payer_name", label: "Payer" },
    { name: "method", label: "Method", options: ["bank_transfer", "upi", "card", "cheque"] },
    { name: "customer_number", label: "Customer number", optional: true }, { name: "memo", label: "Memo", optional: true }] },
  { title: "Create a lead", path: "/sales/leads", permission: "lead.create", fields: [
    { name: "company_name", label: "Company" }, { name: "product_sku", label: "Product SKU" },
    { name: "contact_email", label: "Contact email", optional: true }] },
];

function DirectAction({ action }: { action: Action }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const run = useMutation({
    mutationFn: () => {
      const body: Record<string, string> = {};
      for (const f of action.fields) {
        const v = values[f.name]?.trim();
        if (!v) continue;
        // datetime-local has no zone; the API refuses naive times, so send the browser's offset.
        body[f.name] = f.type === "datetime-local" ? new Date(v).toISOString() : v;
      }
      return api.post<DirectActionResult>(action.path, body);
    },
  });
  return (
    <details className="card">
      <summary>{action.title}</summary>
      <form onSubmit={(e: FormEvent) => { e.preventDefault(); run.mutate(); }}>
        {action.fields.map((f) => (
          <label key={f.name}>
            {f.label}{f.optional ? " (optional)" : ""}
            {f.options ? (
              <select value={values[f.name] ?? ""} onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} required={!f.optional}>
                <option value="" disabled>choose…</option>
                {f.options.map((o) => <option key={o}>{o}</option>)}
              </select>
            ) : (
              <input type={f.type ?? "text"} value={values[f.name] ?? ""} required={!f.optional}
                onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} />
            )}
          </label>
        ))}
        <button disabled={run.isPending}>Run through the executor</button>
      </form>
      {run.data && (
        <p role="status">
          <Status value={run.data.status} /> {run.data.detail ?? ""} · <Link to={`/runs/${run.data.run_id}`}>view run</Link>
        </p>
      )}
      {run.isError && <ErrorBox error={run.error} />}
    </details>
  );
}

export function NewTask({ permissions }: { permissions: string[] }) {
  return (
    <section>
      <h2>New task</h2>
      <p className="muted">Every write goes through the same executor: validation, your role, policy, approvals, audit.</p>
      <FreeText />
      <h3>Direct actions</h3>
      {ACTIONS.filter((a) => permissions.includes(a.permission)).map((a) => <DirectAction key={a.path} action={a} />)}
    </section>
  );
}
