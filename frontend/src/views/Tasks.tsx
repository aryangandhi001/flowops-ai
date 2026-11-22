// Tasks: guided forms are the main way to get work done (no model needed). Each form runs one
// action through the executor (validation, role, policy, approval, audit). Free text is offered
// as a secondary path.
import { useMutation } from "@tanstack/react-query";
import { Building2, CreditCard, LifeBuoy, MessageSquareText, Package, Sparkles, Undo2, UserPlus, type LucideIcon } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { RunSummary } from "../api/types";
import { useAuth } from "../auth";
import { ErrorAlert } from "../components/errors";
import { Combobox, Field, useAction, type Option } from "../components/forms";
import { Drawer } from "../components/overlays";
import { Button, Card, PageHeader } from "../components/ui";
import { searchCustomers, searchInvoices, searchOrders, searchProducts, searchTickets } from "../lib/pickers";

type ActionKey = "ticket" | "refund" | "payment" | "lead";
const ACTIONS: { key: ActionKey | "product" | "company"; title: string; text: string; icon: LucideIcon; permission: string; href?: string }[] = [
  { key: "ticket", title: "Open a support ticket", text: "Log a customer's problem and link the order.", icon: LifeBuoy, permission: "ticket.create" },
  { key: "refund", title: "Request a refund", text: "Refund part or all of an invoice; large amounts go for approval.", icon: Undo2, permission: "refund.request" },
  { key: "payment", title: "Record a payment", text: "Enter a bank transfer, UPI, card or cheque receipt.", icon: CreditCard, permission: "payment.record" },
  { key: "lead", title: "Create a lead", text: "A new enquiry for a product; qualify it later in Sales.", icon: UserPlus, permission: "lead.create" },
  { key: "product", title: "Add a product", text: "Add to the catalog or import a price list.", icon: Package, permission: "catalog.manage", href: "/catalog?new=1" },
  { key: "company", title: "Add a customer", text: "Add a company, its contacts and payment terms.", icon: Building2, permission: "customer.manage", href: "/customers?new=1" },
];

function useForm<T extends Record<string, string>>(initial: T) {
  const [values, setValues] = useState<T>(initial);
  const bind = (k: keyof T) => ({ value: values[k], onChange: (e: { target: { value: string } }) => setValues({ ...values, [k]: e.target.value }) });
  return { values, setValues, bind, reset: () => setValues(initial) };
}

/** Only non-empty values are sent; the executor validates the rest. */
function compact(body: Record<string, string | undefined>): Record<string, string> {
  return Object.fromEntries(Object.entries(body).filter(([, v]) => v !== undefined && v.trim() !== "").map(([k, v]) => [k, v!.trim()])) as Record<string, string>;
}

function FormDrawer({ open, onClose, title, onSubmit, pending, error, children, submitLabel }: {
  open: boolean; onClose: () => void; title: string; onSubmit: () => void; pending: boolean; error: unknown;
  children: ReactNode; submitLabel: string;
}) {
  return (
    <Drawer open={open} onClose={onClose} title={title} eyebrow="New task"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="task-form" loading={pending}>{submitLabel}</Button></>}>
      <form id="task-form" className="stack" onSubmit={(e: FormEvent) => { e.preventDefault(); onSubmit(); }}>
        {children}
        {error ? <ErrorAlert error={error} /> : null}
      </form>
    </Drawer>
  );
}

function TicketForm({ onClose }: { onClose: () => void }) {
  const f = useForm({ channel: "phone", subject: "", description: "" });
  const [customer, setCustomer] = useState<Option | null>(null);
  const [order, setOrder] = useState<Option | null>(null);
  const action = useAction<Record<string, string>>("/support/tickets", { invalidate: ["/support/tickets"], toastErrors: false, onDone: onClose, successTitle: (r) => `Ticket ${(r.result as { ticket_number?: string } | null)?.ticket_number ?? ""} opened` });
  const e = action.fieldErrors;
  return (
    <FormDrawer open onClose={onClose} title="Open a support ticket" submitLabel="Open ticket" pending={action.isPending} error={action.error}
      onSubmit={() => action.mutate(compact({ ...f.values, customer_number: customer?.value, order_number: order?.value }))}>
      <Field label="Customer" optional hint="Search by company name or customer number.">
        {(id, d) => <Combobox id={id} describedBy={d} value={customer} onChange={setCustomer} search={searchCustomers} placeholder="Search customers…" />}
      </Field>
      <Field label="Order" optional>
        {(id) => <Combobox id={id} value={order} onChange={setOrder} search={searchOrders} placeholder="Search orders…" />}
      </Field>
      <Field label="Subject" error={e.subject}>
        {(id, d) => <input id={id} aria-describedby={d} {...f.bind("subject")} required maxLength={200} placeholder="e.g. Barcode scanner keeps jamming" />}
      </Field>
      <Field label="What happened" error={e.description}>
        {(id, d) => <textarea id={id} aria-describedby={d} {...f.bind("description")} required maxLength={4000} rows={4} />}
      </Field>
      <Field label="Channel">
        {(id) => (
          <select id={id} {...f.bind("channel")}>
            <option value="phone">Phone</option><option value="email">Email</option><option value="portal">Portal</option><option value="api">API</option>
          </select>
        )}
      </Field>
    </FormDrawer>
  );
}

/** Values a link can pre-fill (e.g. an invoice's "Record payment" button); the user still checks
 *  and submits the form. */
type Prefill = { invoice: string | null; customer: string | null; company: string | null; amount: string | null };

function RefundForm({ onClose, prefill }: { onClose: () => void; prefill: Prefill }) {
  const f = useForm({ amount: "", reason_code: "damaged_item" });
  const [invoice, setInvoice] = useState<Option | null>(prefill.invoice ? { value: prefill.invoice, label: `${prefill.invoice}${prefill.company ? ` · ${prefill.company}` : ""}` } : null);
  const [ticket, setTicket] = useState<Option | null>(null);
  const action = useAction<Record<string, string>>("/finance/refunds", { invalidate: ["/finance/refunds", "approvals"], toastErrors: false, onDone: onClose });
  const e = action.fieldErrors;
  return (
    <FormDrawer open onClose={onClose} title="Request a refund" submitLabel="Request refund" pending={action.isPending} error={action.error}
      onSubmit={() => action.mutate(compact({ ...f.values, invoice_number: invoice?.value, ticket_number: ticket?.value }))}>
      <Field label="Invoice" error={e.invoice_number} hint="The refund can't exceed what was paid on it.">
        {(id, d) => <Combobox id={id} describedBy={d} value={invoice} onChange={setInvoice} search={searchInvoices} placeholder="Search invoices…" required />}
      </Field>
      <div className="form-grid">
        <Field label="Amount (₹)" error={e.amount}>
          {(id, d) => <input id={id} aria-describedby={d} {...f.bind("amount")} required inputMode="decimal" pattern="^\d+(\.\d{1,2})?$" placeholder="0.00" />}
        </Field>
        <Field label="Reason" error={e.reason_code}>
          {(id) => (
            <select id={id} {...f.bind("reason_code")}>
              <option value="damaged_item">Damaged item</option><option value="wrong_item">Wrong item</option>
              <option value="missing_item">Missing item</option><option value="goodwill">Goodwill</option>
            </select>
          )}
        </Field>
      </div>
      <Field label="Related ticket" optional>
        {(id) => <Combobox id={id} value={ticket} onChange={setTicket} search={searchTickets} placeholder="Search tickets…" />}
      </Field>
      <p className="small muted">Amounts above your company's limit wait for a finance manager's approval.</p>
    </FormDrawer>
  );
}

function nowLocal(): string {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}

function PaymentForm({ onClose, prefill }: { onClose: () => void; prefill: Prefill }) {
  const f = useForm({ payment_reference: "", amount: prefill.amount ?? "", received_at: nowLocal(), payer_name: prefill.company ?? "", method: "bank_transfer", memo: prefill.invoice ?? "" });
  const [customer, setCustomer] = useState<Option | null>(prefill.customer ? { value: prefill.customer, label: prefill.company ?? prefill.customer, sub: prefill.customer } : null);
  const action = useAction<Record<string, string>>("/finance/payments", { invalidate: ["/finance/invoices"], toastErrors: false, onDone: onClose, successTitle: () => "Payment recorded" });
  const e = action.fieldErrors;
  return (
    <FormDrawer open onClose={onClose} title="Record a payment" submitLabel="Record payment" pending={action.isPending} error={action.error}
      onSubmit={() => action.mutate(compact({ ...f.values, received_at: new Date(f.values.received_at).toISOString(), customer_number: customer?.value }))}>
      <div className="form-grid">
        <Field label="Bank reference / UTR" error={e.payment_reference}>
          {(id, d) => <input id={id} aria-describedby={d} {...f.bind("payment_reference")} required maxLength={64} />}
        </Field>
        <Field label="Amount (₹)" error={e.amount}>
          {(id, d) => <input id={id} aria-describedby={d} {...f.bind("amount")} required inputMode="decimal" pattern="^\d+(\.\d{1,2})?$" placeholder="0.00" />}
        </Field>
        <Field label="Received at" error={e.received_at}>
          {(id, d) => <input id={id} aria-describedby={d} type="datetime-local" {...f.bind("received_at")} required />}
        </Field>
        <Field label="Method">
          {(id) => (
            <select id={id} {...f.bind("method")}>
              <option value="bank_transfer">Bank transfer</option><option value="upi">UPI</option><option value="card">Card</option><option value="cheque">Cheque</option>
            </select>
          )}
        </Field>
      </div>
      <Field label="Paid by" error={e.payer_name}>
        {(id, d) => <input id={id} aria-describedby={d} {...f.bind("payer_name")} required maxLength={200} />}
      </Field>
      <Field label="Customer" optional hint="Helps match the payment to open invoices.">
        {(id, d) => <Combobox id={id} describedBy={d} value={customer} onChange={setCustomer} search={searchCustomers} placeholder="Search customers…" />}
      </Field>
      <Field label="Memo" optional>
        {(id) => <input id={id} {...f.bind("memo")} maxLength={500} />}
      </Field>
    </FormDrawer>
  );
}

function LeadForm({ onClose }: { onClose: () => void }) {
  const f = useForm({ company_name: "", quantity: "", budget_amount: "", contact_name: "", contact_email: "", source: "phone" });
  const [product, setProduct] = useState<Option | null>(null);
  const navigate = useNavigate();
  const action = useAction<Record<string, string>>("/sales/leads", {
    invalidate: ["/sales/leads"], toastErrors: false, successTitle: () => "Lead created",
    onDone: () => { onClose(); navigate("/sales?tab=leads"); },
  });
  const e = action.fieldErrors;
  return (
    <FormDrawer open onClose={onClose} title="Create a lead" submitLabel="Create lead" pending={action.isPending} error={action.error}
      onSubmit={() => action.mutate(compact({ ...f.values, product_sku: product?.value }))}>
      <Field label="Company" error={e.company_name} hint="An existing company is matched by name; a new one is created.">
        {(id, d) => <input id={id} aria-describedby={d} {...f.bind("company_name")} required minLength={2} maxLength={200} />}
      </Field>
      <Field label="Product" error={e.product_sku}>
        {(id, d) => <Combobox id={id} describedBy={d} value={product} onChange={setProduct} search={searchProducts} placeholder="Search the catalog…" required />}
      </Field>
      <div className="form-grid">
        <Field label="Quantity" optional error={e.quantity}>
          {(id, d) => <input id={id} aria-describedby={d} {...f.bind("quantity")} inputMode="numeric" pattern="^\d+$" />}
        </Field>
        <Field label="Budget (₹)" optional error={e.budget_amount}>
          {(id, d) => <input id={id} aria-describedby={d} {...f.bind("budget_amount")} inputMode="decimal" pattern="^\d+(\.\d{1,2})?$" />}
        </Field>
        <Field label="Contact name" optional>
          {(id) => <input id={id} {...f.bind("contact_name")} maxLength={160} />}
        </Field>
        <Field label="Contact email" optional error={e.contact_email}>
          {(id, d) => <input id={id} aria-describedby={d} type="email" {...f.bind("contact_email")} />}
        </Field>
      </div>
      <Field label="Source">
        {(id) => (
          <select id={id} {...f.bind("source")}>
            <option value="phone">Phone</option><option value="email">Email</option><option value="website">Website</option>
            <option value="referral">Referral</option><option value="event">Event</option><option value="partner">Partner</option>
          </select>
        )}
      </Field>
      <p className="small muted">A complete lead (contact, quantity and a realistic budget) qualifies automatically when you score it.</p>
    </FormDrawer>
  );
}

/** Free text: a workflow run. Config B is benchmark-only (04 §2.2), so the UI offers A and C. */
function FreeText() {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [config, setConfig] = useState<"flowops" | "deterministic">("deterministic");
  const submit = useMutation({
    mutationFn: () => api.post<RunSummary>("/workflow-runs", { request_text: text, system_config: config }),
    onSuccess: (run) => navigate(`/runs/${run.id}`),
  });
  return (
    <Card title="Describe it in your own words" hint="For requests that don't fit a form. The guided forms above are faster and always understood.">
      <form className="stack" onSubmit={(e: FormEvent) => { e.preventDefault(); submit.mutate(); }}>
        <Field label="Request" hint="Name the order, invoice or quote number and what should happen.">
          {(id, d) => (
            <textarea id={id} aria-describedby={d} rows={3} value={text} onChange={(e) => setText(e.target.value)} required maxLength={4000}
              placeholder="e.g. Orion Logistics says one scanner on ORD-1005 arrived cracked; they want a refund." />
          )}
        </Field>
        <div className="row-between">
          <label className="row small muted">
            Handled by
            <select className="select select-sm" style={{ width: "auto" }} value={config} onChange={(e) => setConfig(e.target.value as typeof config)} aria-label="Configuration">
              <option value="deterministic">Rules (no AI model)</option>
              <option value="flowops">FlowOps AI (needs a model)</option>
            </select>
          </label>
          <Button type="submit" variant="secondary" icon={Sparkles} loading={submit.isPending}>{submit.isPending ? "Running…" : "Submit"}</Button>
        </div>
        {submit.isError && <ErrorAlert error={submit.error} />}
      </form>
    </Card>
  );
}

export function Tasks() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const open = params.get("action") as ActionKey | null;
  const close = () => {
    const next = new URLSearchParams(params);
    for (const k of ["action", "invoice", "customer", "company", "amount"]) next.delete(k);
    setParams(next, { replace: true });
  };
  const can = (p: string) => Boolean(user?.permissions.includes(p));
  const actions = ACTIONS.filter((a) => can(a.permission));
  const prefill: Prefill = { invoice: params.get("invoice"), customer: params.get("customer"), company: params.get("company"), amount: params.get("amount") };
  return (
    <>
      <PageHeader title="Tasks" description="Pick what you need to do. Every action is checked against your role and your company's policies, and recorded." />
      <h2 className="section-title">Guided forms</h2>
      {actions.length === 0 ? <p className="muted">Your role has no forms here; your work happens in Approvals and Escalations.</p> : (
        <div className="action-grid" style={{ marginBottom: 24 }}>
          {actions.map((a) => (
            <button key={a.key} className="action-card" onClick={() => (a.href ? navigate(a.href) : setParams({ action: a.key }))}>
              <div className="item-icon brand"><a.icon aria-hidden="true" /></div>
              <div><div className="title">{a.title}</div><div className="text">{a.text}</div></div>
            </button>
          ))}
        </div>
      )}
      <h2 className="section-title"><MessageSquareText size={14} style={{ verticalAlign: -2 }} /> Free text</h2>
      <FreeText />
      {open === "ticket" && can("ticket.create") && <TicketForm onClose={close} />}
      {open === "refund" && can("refund.request") && <RefundForm onClose={close} prefill={prefill} />}
      {open === "payment" && can("payment.record") && <PaymentForm onClose={close} prefill={prefill} />}
      {open === "lead" && can("lead.create") && <LeadForm onClose={close} />}
    </>
  );
}
