import { CreditCard, Undo2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import type { CreditNoteRow, InvoiceRow, RefundRow } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, FilterSelect } from "../components/DataTable";
import { useAction } from "../components/forms";
import { Drawer } from "../components/overlays";
import { Tabs } from "../components/Tabs";
import { Button, ButtonLink, KeyValue, Money, PageHeader, StatusPill, When } from "../components/ui";
import { formatDate, formatDateTime, label } from "../lib/format";
import { useOpenParam, useRowByNumber } from "../lib/useOpen";

function InvoiceDrawer({ invoice, onClose }: { invoice: InvoiceRow; onClose: () => void }) {
  const { user } = useAuth();
  const can = (p: string) => Boolean(user?.permissions.includes(p));
  const paidShare = Number(invoice.total_amount) > 0 ? Math.min(100, (Number(invoice.amount_paid) / Number(invoice.total_amount)) * 100) : 0;
  const refundable = Number(invoice.amount_paid) - Number(invoice.amount_refunded) > 0;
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
        ["Order", <Link to={`/support?tab=orders&open=${invoice.order_number}`}>{invoice.order_number}</Link>],
        ["Issued", formatDate(invoice.issue_date)], ["Due", formatDate(invoice.due_date)],
        ["Outstanding", <Money value={invoice.outstanding} className="strong" />],
        ["Refunded", <Money value={invoice.amount_refunded} />], ["Credited", <Money value={invoice.amount_credited} />],
        ["Reconciliation", <StatusPill value={invoice.reconciliation_status} />],
      ]} />
      <p className="small muted">The legal tax invoice is issued from your accounting software; this record tracks payments, refunds and credits against it.</p>
    </Drawer>
  );
}

function Invoices() {
  const nav = useOpenParam();
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState<InvoiceRow | null>(null);
  const linked = useRowByNumber<InvoiceRow>("/finance/invoices", selected ? null : nav.open, (r) => r.invoice_number);
  const current = selected ?? linked.data ?? null;
  return (
    <>
      <DataTable<InvoiceRow> label="Invoices" path="/finance/invoices" params={{ status: status || undefined }} rowKey={(r) => r.id}
        searchPlaceholder="Search invoice, order or company" onRowClick={setSelected}
        filters={<FilterSelect label="Status" value={status} onChange={setStatus} options={[["", "All statuses"], ["issued", "Issued"], ["partially_paid", "Partially paid"], ["paid", "Paid"], ["void", "Void"]]} />}
        emptyTitle="No invoices yet" empty="Invoices are generated from orders."
        columns={[
          { header: "Invoice", primary: true, cell: (r) => r.invoice_number },
          { header: "Customer", cell: (r) => r.company },
          { header: "Status", cell: (r) => <StatusPill value={r.status} /> },
          { header: "Total", align: "right", cell: (r) => <Money value={r.total_amount} /> },
          { header: "Outstanding", align: "right", cell: (r) => <Money value={r.outstanding} className={Number(r.outstanding) > 0 ? "strong" : ""} /> },
          { header: "Due", cell: (r) => formatDate(r.due_date) },
        ]} />
      {current && <InvoiceDrawer invoice={current} onClose={() => { setSelected(null); nav.set(null); }} />}
    </>
  );
}

function RefundDrawer({ refund, onClose }: { refund: RefundRow; onClose: () => void }) {
  const { user } = useAuth();
  const process = useAction<Record<string, never>>(`/finance/refunds/${refund.refund_number}/process`, { invalidate: ["/finance/refunds", "approvals"], onDone: onClose, successTitle: () => `Refund ${refund.refund_number} processed` });
  const settle = useAction<Record<string, never>>(`/finance/refunds/${refund.refund_number}/settle`, { invalidate: ["/finance/refunds"], onDone: onClose, successTitle: () => `Refund ${refund.refund_number} settled` });
  const canProcess = user?.permissions.includes("refund.process");
  return (
    <Drawer open onClose={onClose} eyebrow="Refund" title={refund.refund_number}
      footer={canProcess && <>
        {(refund.status === "requested" || refund.status === "approved") && <Button loading={process.isPending} onClick={() => process.mutate({})}>Process refund</Button>}
        {refund.status === "processing" && <Button loading={settle.isPending} onClick={() => settle.mutate({})}>Check payout status</Button>}
      </>}>
      <div className="amount-lg"><Money value={refund.amount} /></div>
      <KeyValue items={[
        ["Status", <StatusPill value={refund.status} />],
        ["Invoice", <Link to={`/finance?tab=invoices&open=${refund.invoice_number}`}>{refund.invoice_number}</Link>],
        ["Ticket", refund.ticket_number ? <Link to={`/support?tab=tickets&open=${refund.ticket_number}`}>{refund.ticket_number}</Link> : "—"],
        ["Reason", label(refund.reason_code)],
        ["Payout reference", refund.gateway_reference ?? "—"],
        ["Failure", refund.failure_reason ?? "—"],
        ["Requested", formatDateTime(refund.created_at)], ["Processed", formatDateTime(refund.processed_at)],
      ]} />
      <p className="small muted">Refunds above the auto-approval limit wait for a finance manager before they are paid.</p>
    </Drawer>
  );
}

function Refunds() {
  const nav = useOpenParam();
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState<RefundRow | null>(null);
  const linked = useRowByNumber<RefundRow>("/finance/refunds", selected ? null : nav.open, (r) => r.refund_number);
  const current = selected ?? linked.data ?? null;
  return (
    <>
      <DataTable<RefundRow> label="Refunds" path="/finance/refunds" params={{ status: status || undefined }} rowKey={(r) => r.id}
        searchPlaceholder="Search refund or invoice" onRowClick={setSelected}
        filters={<FilterSelect label="Status" value={status} onChange={setStatus} options={[["", "All statuses"], ["requested", "Requested"], ["pending_approval", "Pending approval"], ["approved", "Approved"], ["processing", "Processing"], ["processed", "Processed"], ["failed", "Failed"], ["rejected", "Rejected"]]} />}
        emptyTitle="No refunds yet" empty="Refund requests appear here."
        columns={[
          { header: "Refund", primary: true, cell: (r) => r.refund_number },
          { header: "Invoice", cell: (r) => r.invoice_number },
          { header: "Reason", cell: (r) => label(r.reason_code) },
          { header: "Status", cell: (r) => <StatusPill value={r.status} /> },
          { header: "Amount", align: "right", cell: (r) => <Money value={r.amount} /> },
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
