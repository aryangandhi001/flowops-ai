import { useQuery } from "@tanstack/react-query";
import { CreditCard, Landmark, PencilLine, Undo2, Upload } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { CreditNoteRow, InvoiceRow, RefundDetail, RefundRow } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, FilterSelect } from "../components/DataTable";
import { ErrorAlert } from "../components/errors";
import { ImportDialog } from "../components/ImportDialog";
import { Field, useAction } from "../components/forms";
import { ConfirmDialog, Dialog, Drawer } from "../components/overlays";
import { Tabs } from "../components/Tabs";
import { Button, ButtonLink, KeyValue, LoadingRows, Money, PageHeader, StatusPill, When } from "../components/ui";
import { useAuthConfig, useManualPayouts } from "../lib/config";
import { formatDate, formatDateTime, formatMoney, label } from "../lib/format";
import { useOpenParam, useRowByNumber } from "../lib/useOpen";

function InvoiceDrawer({ invoice, onClose }: { invoice: InvoiceRow; onClose: () => void }) {
  const { user } = useAuth();
  const can = (p: string) => Boolean(user?.permissions.includes(p));
  const paidShare = Number(invoice.total_amount) > 0 ? Math.min(100, (Number(invoice.amount_paid) / Number(invoice.total_amount)) * 100) : 0;
  const opening = invoice.kind === "opening_balance";   // refunds and credits stay in the accounting software
  const refundable = !opening && Number(invoice.amount_paid) - Number(invoice.amount_refunded) > 0;
  const owed = Number(invoice.outstanding) > 0;
  const link = (action: string, extra: Record<string, string>) =>
    `/tasks?${new URLSearchParams({ action, invoice: invoice.invoice_number, company: invoice.company, ...extra }).toString()}`;
  const footer = (can("refund.request") && refundable) || (can("payment.record") && owed) ? <>
    {can("refund.request") && refundable && <ButtonLink to={link("refund", {})} icon={Undo2}>Request a refund</ButtonLink>}
    {can("payment.record") && owed && <ButtonLink to={link("payment", { customer: invoice.customer_number, amount: invoice.outstanding })} variant="primary" icon={CreditCard}>Record payment</ButtonLink>}
  </> : undefined;
  return (
    <Drawer open onClose={onClose} eyebrow="Invoice" title={invoice.invoice_number} footer={footer}>
      <div className="stack-sm">
        <div className="row-between"><span className="muted">Paid</span><span><Money value={invoice.amount_paid} /> of <Money value={invoice.total_amount} /></span></div>
        <div className="bar-track"><div className="bar-fill" style={{ width: `${paidShare}%` }} /></div>
      </div>
      <KeyValue items={[
        ["Customer", <>{invoice.company} <span className="tag">{invoice.customer_number}</span></>],
        ["Status", <StatusPill value={invoice.status} />],
        opening
          ? ["Opening balance", <>{invoice.external_number} <span className="muted small">from your accounting software</span></>]
          : ["Order", <Link to={`/support?tab=orders&open=${invoice.order_number}`}>{invoice.order_number}</Link>],
        ["Issued", formatDate(invoice.issue_date)], ["Due", formatDate(invoice.due_date)],
        ["Outstanding", <Money value={invoice.outstanding} className="strong" />],
        ["Refunded", <Money value={invoice.amount_refunded} />], ["Credited", <Money value={invoice.amount_credited} />],
        ["Reconciliation", <StatusPill value={invoice.reconciliation_status} />],
      ]} />
      <p className="small muted">{opening
        ? "Imported for the amount still to collect when you started using FlowOps. Record payments here; refunds and credit notes for it are handled in your accounting software."
        : "The legal tax invoice is issued from your accounting software; this record tracks payments, refunds and credits against it."}</p>
    </Drawer>
  );
}

const OPENING_TEMPLATE = "external_number,customer,issue_date,due_date,total,amount_paid\nTLY/2026/0412,Godavari Prints Pvt Ltd,31-10-2026,30-11-2026,118000.00,18000.00\n";

function Invoices() {
  const { user } = useAuth();
  const [importing, setImporting] = useState(false);
  const nav = useOpenParam();
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState<InvoiceRow | null>(null);
  const linked = useRowByNumber<InvoiceRow>("/finance/invoices", selected ? null : nav.open, (r) => r.invoice_number);
  const current = selected ?? linked.data ?? null;
  return (
    <>
      {user?.permissions.includes("customer.credit") && (
        <div className="row" style={{ justifyContent: "flex-end", marginBottom: 12 }}>
          <Button variant="secondary" icon={Upload} onClick={() => setImporting(true)}>Import open invoices</Button>
        </div>
      )}
      <DataTable<InvoiceRow> label="Invoices" path="/finance/invoices" params={{ status: status || undefined }} rowKey={(r) => r.id}
        searchPlaceholder="Search invoice, order, company or your accounting number" onRowClick={setSelected}
        filters={<FilterSelect label="Status" value={status} onChange={setStatus} options={[["", "All statuses"], ["issued", "Issued"], ["partially_paid", "Partially paid"], ["paid", "Paid"], ["void", "Void"]]} />}
        emptyTitle="No invoices yet" empty="Invoices are generated from orders."
        columns={[
          { header: "Invoice", primary: true, cell: (r) => r.kind === "opening_balance"
            ? <>{r.invoice_number} <StatusPill tone="info">Opening balance</StatusPill></> : r.invoice_number },
          { header: "Customer", cell: (r) => r.company },
          { header: "Status", cell: (r) => <StatusPill value={r.status} /> },
          { header: "Total", align: "right", cell: (r) => <Money value={r.total_amount} /> },
          { header: "Outstanding", align: "right", cell: (r) => <Money value={r.outstanding} className={Number(r.outstanding) > 0 ? "strong" : ""} /> },
          { header: "Due", cell: (r) => formatDate(r.due_date) },
        ]} />
      {current && <InvoiceDrawer invoice={current} onClose={() => { setSelected(null); nav.set(null); }} />}
      <ImportDialog open={importing} onClose={() => setImporting(false)} kind="opening_invoices" title="Import open invoices"
        template={OPENING_TEMPLATE} templateName="open-invoices.csv" invalidate={["/finance/invoices"]}
        help="Invoices still unpaid in Tally or Zoho when you start using FlowOps: one row each, for an existing customer (company name or domain). Dates as 31-10-2026 or 2026-10-31; due_date may be left empty (the customer's payment terms apply). FlowOps tracks what is left to collect: total minus amount_paid." />
    </>
  );
}

/** A refund's state in words: "Payout due" while it waits for finance to pay it from the bank. */
export function RefundStatus({ refund }: { refund: RefundRow }) {
  return refund.awaiting_payout ? <StatusPill value="payout_due" /> : <StatusPill value={refund.status} />;
}

const UTR = /^[A-Z0-9]{6,22}$/;
const normalise = (v: string) => v.replace(/[\s-]/g, "").toUpperCase();
const METHODS: [string, string][] = [["neft", "NEFT"], ["rtgs", "RTGS"], ["imps", "IMPS"], ["upi", "UPI"], ["cheque", "Cheque"], ["other", "Other"]];

function PaidWithList({ detail }: { detail: RefundDetail | undefined }) {
  if (!detail) return <LoadingRows rows={2} label="Loading payments" />;
  if (detail.paid_with.length === 0) return <p className="small muted">No payment is allocated to {detail.invoice_number}.</p>;
  return (
    <table className="lines">
      <thead><tr><th>Received</th><th>Method</th><th>Reference</th><th className="right">Amount</th></tr></thead>
      <tbody>
        {detail.paid_with.map((p) => (
          <tr key={p.payment_reference}>
            <td>{formatDate(p.received_at)}<div className="cell-sub">{p.payer_name}</div></td>
            <td>{label(p.method)}</td>
            <td className="mono">{p.payment_reference}</td>
            <td className="right"><Money value={p.amount} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Manual payout mode: finance paid the refund from the bank; record the UTR. The amount is the
 *  refund's and cannot be edited; a confirmation repeats the UTR and amount before saving. */
function RecordPayout({ refund, onDone }: { refund: RefundRow; onDone: () => void }) {
  const today = useAuthConfig().data?.business_date ?? new Date().toISOString().slice(0, 10);
  const [reference, setReference] = useState("");
  const [method, setMethod] = useState("neft");
  const [paidOn, setPaidOn] = useState(today);
  const [note, setNote] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [touched, setTouched] = useState(false);
  const action = useAction<Record<string, string>>(`/finance/refunds/${refund.refund_number}/payout`, {
    invalidate: ["/finance/refunds", "/finance/invoices", "/finance/credit-notes", "/support/tickets", "payouts"],
    toastErrors: false, onDone,
    successTitle: () => `Refund ${refund.refund_number} marked paid`,
  });
  const utr = normalise(reference);
  const localError = touched && !UTR.test(utr) ? "Enter the bank reference: 6 to 22 letters and digits (spaces and dashes are ignored)." : undefined;
  const e = action.fieldErrors;
  const body = { reference: utr, method, amount: refund.amount, paid_on: paidOn, ...(note.trim() ? { note: note.trim() } : {}) };
  return (
    <>
      <form id="payout-form" className="stack" onSubmit={(ev: FormEvent) => { ev.preventDefault(); setTouched(true); if (UTR.test(utr)) setConfirming(true); }}>
        <div className="form-grid">
          <Field label="Bank reference (UTR)" error={localError ?? e.reference} hint="From your bank statement or the transfer receipt.">
            {(id, d) => <input id={id} aria-describedby={d} className="mono" value={reference} onChange={(ev) => setReference(ev.target.value)} onBlur={() => setTouched(true)}
              required maxLength={40} autoComplete="off" spellCheck={false} placeholder="e.g. HDFCN52026102012345678" aria-invalid={Boolean(localError ?? e.reference) || undefined} />}
          </Field>
          <Field label="Paid by" error={e.method}>
            {(id) => <select id={id} value={method} onChange={(ev) => setMethod(ev.target.value)}>{METHODS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>}
          </Field>
          <Field label="Amount paid" hint="Always the full refund amount." error={e.amount}>
            {(id, d) => <input id={id} aria-describedby={d} value={formatMoney(refund.amount)} readOnly aria-readonly="true" />}
          </Field>
          <Field label="Paid on" error={e.paid_on}>
            {(id) => <input id={id} type="date" value={paidOn} max={today} onChange={(ev) => setPaidOn(ev.target.value)} required />}
          </Field>
        </div>
        <Field label="Note" optional error={e.note}>
          {(id) => <input id={id} value={note} onChange={(ev) => setNote(ev.target.value)} maxLength={500} placeholder="e.g. Paid from the HDFC current account" />}
        </Field>
        {action.error && !Object.keys(e).length ? <ErrorAlert error={action.error} /> : null}
      </form>
      <ConfirmDialog open={confirming} onClose={() => setConfirming(false)} loading={action.isPending} confirmLabel="Yes, mark it paid"
        title={`Record the payout for ${refund.refund_number}?`}
        onConfirm={() => action.mutate(body, { onSettled: () => setConfirming(false) })}>
        <p className="lead"><Money value={refund.amount} className="strong" /> paid to {refund.company} by {label(method)} on {formatDate(paidOn)}, bank reference <strong className="mono">{utr}</strong>.</p>
        <p>This marks the refund paid, issues the paired credit note, updates {refund.invoice_number}{refund.ticket_number ? ` and resolves ticket ${refund.ticket_number}` : ""}. Check the reference against your bank statement first.</p>
      </ConfirmDialog>
    </>
  );
}

function CorrectReference({ refund, open, onClose }: { refund: RefundRow; open: boolean; onClose: () => void }) {
  const [reference, setReference] = useState("");
  const [reason, setReason] = useState("");
  const action = useAction<Record<string, string>>(`/finance/refunds/${refund.refund_number}/payout/correction`, {
    invalidate: ["/finance/refunds"], toastErrors: false, onDone: onClose,
    successTitle: () => `Bank reference corrected on ${refund.refund_number}`,
  });
  const utr = normalise(reference);
  const e = action.fieldErrors;
  return (
    <Dialog open={open} onClose={onClose} title="Correct the bank reference">
      <form className="stack" onSubmit={(ev: FormEvent) => { ev.preventDefault(); action.mutate({ reference: utr, reason: reason.trim() }); }}>
        <p className="small muted">Recorded: <span className="mono">{refund.payout?.reference}</span>. The amount and date cannot change; the old reference stays in the audit log.</p>
        <Field label="Correct reference (UTR)" error={e.reference}>
          {(id) => <input id={id} className="mono" value={reference} onChange={(ev) => setReference(ev.target.value)} required maxLength={40} autoComplete="off" spellCheck={false} />}
        </Field>
        <Field label="Reason" error={e.reason} hint="e.g. Two digits swapped when it was entered.">
          {(id, d) => <input id={id} aria-describedby={d} value={reason} onChange={(ev) => setReason(ev.target.value)} required minLength={5} maxLength={500} />}
        </Field>
        {action.error && !Object.keys(e).length ? <ErrorAlert error={action.error} /> : null}
        <div className="form-actions">
          <Button variant="secondary" type="button" onClick={onClose}>Cancel</Button>
          <Button type="submit" loading={action.isPending} disabled={!UTR.test(utr) || reason.trim().length < 5}>Save correction</Button>
        </div>
      </form>
    </Dialog>
  );
}

export function RefundDrawer({ refund, onClose }: { refund: RefundRow; onClose: () => void }) {
  const { user } = useAuth();
  const manual = useManualPayouts();
  const [correcting, setCorrecting] = useState(false);
  const detail = useQuery({
    queryKey: ["/finance/refunds", "detail", refund.refund_number],
    queryFn: () => api.get<RefundDetail>(`/finance/refunds/${refund.refund_number}`),
  });
  const current: RefundRow = detail.data ?? refund;
  const process = useAction<Record<string, never>>(`/finance/refunds/${refund.refund_number}/process`, { invalidate: ["/finance/refunds", "approvals", "payouts"], onDone: onClose, successTitle: () => `Refund ${refund.refund_number} processed` });
  const settle = useAction<Record<string, never>>(`/finance/refunds/${refund.refund_number}/settle`, { invalidate: ["/finance/refunds"], onDone: onClose, successTitle: () => `Refund ${refund.refund_number} settled` });
  const can = (p: string) => Boolean(user?.permissions.includes(p));
  const due = current.awaiting_payout;
  const canProcess = current.status === "requested" || current.status === "approved";
  const canCheck = current.status === "processing" && !manual;
  const footer = can("refund.process") && (canProcess || canCheck || due) ? <>
    {canProcess && <Button loading={process.isPending} onClick={() => process.mutate({})}>Process refund</Button>}
    {canCheck && <Button loading={settle.isPending} onClick={() => settle.mutate({})}>Check payout status</Button>}
    {due && <><Button variant="secondary" onClick={onClose}>Not yet</Button><Button type="submit" form="payout-form" icon={Landmark}>Record payout</Button></>}
  </> : undefined;
  return (
    <Drawer open onClose={onClose} eyebrow="Refund" title={refund.refund_number} footer={footer} wide={due}>
      <div className="row-between">
        <div className="amount-lg"><Money value={current.amount} /></div>
        <RefundStatus refund={current} />
      </div>
      {due && (
        <div className="alert warning">
          <Landmark aria-hidden="true" />
          <div>
            <div className="alert-title">Approved: pay it from your bank</div>
            <div className="alert-text">Send <Money value={current.amount} /> to {current.company}, then record the bank reference here. FlowOps does not move money; recording the payout completes the refund{current.ticket_number ? " and closes the ticket" : ""}.</div>
          </div>
        </div>
      )}
      <KeyValue items={[
        ["Customer", <>{current.company} <span className="tag">{current.customer_number}</span></>],
        ["Invoice", <Link to={`/finance?tab=invoices&open=${current.invoice_number}`}>{current.invoice_number}</Link>],
        ["Ticket", current.ticket_number ? <Link to={`/support?tab=tickets&open=${current.ticket_number}`}>{current.ticket_number}</Link> : "—"],
        ["Reason", label(current.reason_code)],
        ...(!current.payout && current.gateway_reference ? [["Payout reference", <span className="mono">{current.gateway_reference}</span>] as [string, ReactNode]] : []),
        ...(current.failure_reason ? [["Failure", current.failure_reason] as [string, ReactNode]] : []),
        ["Requested", formatDateTime(current.created_at)],
        ...(current.processed_at ? [["Paid", formatDateTime(current.processed_at)] as [string, ReactNode]] : []),
      ]} />
      {(due || current.payout) && (
        <section className="stack-sm">
          <h3 className="section-title">How the customer paid</h3>
          <PaidWithList detail={detail.data} />
        </section>
      )}
      {current.payout && (
        <section className="stack-sm">
          <div className="row-between">
            <h3 className="section-title">Bank payout</h3>
            {can("refund.approve") && <Button variant="ghost" size="sm" icon={PencilLine} onClick={() => setCorrecting(true)}>Correct reference</Button>}
          </div>
          <KeyValue items={[
            ["Bank reference", <span className="mono strong">{current.payout.reference}</span>],
            ["Paid by", label(current.payout.method)], ["Paid on", formatDate(current.payout.paid_on)],
            ["Recorded by", <>{current.payout.recorded_by_name} · <When at={current.payout.created_at} /></>],
            ...(current.payout.note ? [["Note", current.payout.note] as [string, ReactNode]] : []),
          ]} />
          <CorrectReference refund={current} open={correcting} onClose={() => setCorrecting(false)} />
        </section>
      )}
      {due && can("refund.process") && (
        <section className="stack-sm">
          <h3 className="section-title">Record the payout</h3>
          <RecordPayout refund={current} onDone={onClose} />
        </section>
      )}
      {!due && !current.payout && <p className="small muted">Refunds above the auto-approval limit wait for a finance manager before they are paid.</p>}
    </Drawer>
  );
}

function Refunds() {
  const nav = useOpenParam();
  const manual = useManualPayouts();
  const [params] = useSearchParams();
  const [status, setStatus] = useState(params.get("filter") === "due" ? "due" : "");
  const [selected, setSelected] = useState<RefundRow | null>(null);
  const linked = useRowByNumber<RefundRow>("/finance/refunds", selected ? null : nav.open, (r) => r.refund_number);
  const current = selected ?? linked.data ?? null;
  const options: [string, string][] = [["", "All statuses"], ...(manual ? [["due", "Payout due"] as [string, string]] : []), ["requested", "Requested"], ["pending_approval", "Pending approval"], ["approved", "Approved"], ["processing", "Processing"], ["processed", "Processed"], ["failed", "Failed"], ["rejected", "Rejected"]];
  return (
    <>
      <DataTable<RefundRow> label="Refunds" path="/finance/refunds" params={status === "due" ? { due: "true" } : { status: status || undefined }} rowKey={(r) => r.id}
        searchPlaceholder="Search refund, invoice, company or UTR" onRowClick={setSelected}
        filters={<FilterSelect label="Status" value={status} onChange={setStatus} options={options} />}
        emptyTitle={status === "due" ? "No payouts to make" : "No refunds yet"}
        empty={status === "due" ? "Approved refunds that still need paying from the bank appear here." : "Refund requests appear here."}
        columns={[
          { header: "Refund", primary: true, cell: (r) => r.refund_number },
          { header: "Customer", cell: (r) => <>{r.company}<div className="cell-sub">{r.invoice_number}</div></> },
          { header: "Reason", cell: (r) => label(r.reason_code) },
          { header: "Status", cell: (r) => <RefundStatus refund={r} /> },
          { header: "Amount", align: "right", cell: (r) => <Money value={r.amount} className={r.awaiting_payout ? "strong" : ""} /> },
          { header: "Requested", cell: (r) => <When at={r.created_at} /> },
        ]} />
      {current && <RefundDrawer refund={current} onClose={() => { setSelected(null); nav.set(null); }} />}
    </>
  );
}

function CreditNotes() {
  return (
    <DataTable<CreditNoteRow> label="Credit notes" path="/finance/credit-notes" rowKey={(r) => r.id}
      emptyTitle="No credit notes yet" empty="Credit notes issued against invoices appear here."
      columns={[
        { header: "Credit note", primary: true, cell: (r) => r.credit_note_number },
        { header: "Invoice", cell: (r) => r.invoice_number },
        { header: "Paired refund", cell: (r) => r.refund_number ?? "—" },
        { header: "Reason", cell: (r) => label(r.reason_code) },
        { header: "Amount", align: "right", cell: (r) => <Money value={r.amount} /> },
        { header: "Issued", cell: (r) => <When at={r.issued_at} /> },
      ]} />
  );
}

export function Finance() {
  const { user } = useAuth();
  return (
    <>
      <PageHeader title="Finance" description="Invoices, payments, refunds and credit notes. Amounts are in rupees; refunds above your limit need a finance manager's approval."
        actions={user?.permissions.includes("payment.record") && <ButtonLink to="/tasks?action=payment" variant="primary" icon={CreditCard}>Record a payment</ButtonLink>} />
      <Tabs tabs={{ invoices: "Invoices", refunds: "Refunds", credit: "Credit notes" }}>
        {(tab) => (tab === "invoices" ? <Invoices /> : tab === "refunds" ? <Refunds /> : <CreditNotes />)}
      </Tabs>
    </>
  );
}
