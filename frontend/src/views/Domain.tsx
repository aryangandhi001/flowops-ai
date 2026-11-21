import { useState } from "react";
import type {
  CreditNoteRow, InvoiceRow, LeadRow, OpportunityRow, OrderRow, QuoteRow, RefundRow, TicketRow,
} from "../api/types";
import { CursorTable } from "../components/CursorTable";
import { Money, Status, When } from "../components/states";

function Tabs<K extends string>({ tabs, children }: { tabs: Record<K, string>; children: (tab: K) => React.ReactNode }) {
  const keys = Object.keys(tabs) as K[];
  const [tab, setTab] = useState<K>(keys[0] as K);
  return (
    <>
      <div className="tabs" role="tablist">
        {keys.map((k) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "active" : ""} onClick={() => setTab(k)}>{tabs[k]}</button>
        ))}
      </div>
      {children(tab)}
    </>
  );
}

export function Sales() {
  return (
    <section>
      <h2>Sales</h2>
      <Tabs tabs={{ leads: "Leads", opportunities: "Opportunities", quotes: "Quotes" }}>
        {(tab) => tab === "leads" ? (
          <CursorTable<LeadRow> path="/sales/leads" rowKey={(r) => r.id} columns={[
            { header: "Company", cell: (r) => r.company }, { header: "Product", cell: (r) => r.product_sku ?? "—" },
            { header: "Qty", cell: (r) => r.quantity ?? "—" }, { header: "Budget", cell: (r) => <Money value={r.budget_amount} /> },
            { header: "Score", cell: (r) => r.qualification_score ?? "—" }, { header: "Status", cell: (r) => <Status value={r.status} /> },
            { header: "Created", cell: (r) => <When at={r.created_at} /> }]} />
        ) : tab === "opportunities" ? (
          <CursorTable<OpportunityRow> path="/sales/opportunities" rowKey={(r) => r.id} columns={[
            { header: "#", cell: (r) => r.id }, { header: "Company", cell: (r) => r.company },
            { header: "Stage", cell: (r) => <Status value={r.stage} /> }, { header: "Expected value", cell: (r) => <Money value={r.expected_value} /> },
            { header: "Created", cell: (r) => <When at={r.created_at} /> }]} />
        ) : (
          <CursorTable<QuoteRow> path="/sales/quotes" rowKey={(r) => r.id} columns={[
            { header: "Quote", cell: (r) => r.quote_number }, { header: "Company", cell: (r) => r.company },
            { header: "Status", cell: (r) => <Status value={r.status} /> }, { header: "Discount", cell: (r) => `${r.discount_pct}%` },
            { header: "Total", cell: (r) => <Money value={r.total} /> }, { header: "Valid until", cell: (r) => r.valid_until ?? "—" }]} />
        )}
      </Tabs>
    </section>
  );
}

export function Support() {
  return (
    <section>
      <h2>Support</h2>
      <Tabs tabs={{ tickets: "Tickets", orders: "Orders" }}>
        {(tab) => tab === "tickets" ? (
          <CursorTable<TicketRow> path="/support/tickets" rowKey={(r) => r.id} columns={[
            { header: "Ticket", cell: (r) => r.ticket_number }, { header: "Subject", cell: (r) => r.subject },
            { header: "Customer", cell: (r) => r.customer_number ?? "—" }, { header: "Order", cell: (r) => r.order_number ?? "—" },
            { header: "Category", cell: (r) => r.category ?? "—" }, { header: "Status", cell: (r) => <Status value={r.status} /> },
            { header: "Resolution", cell: (r) => r.resolution_type ?? "" }, { header: "Opened", cell: (r) => <When at={r.created_at} /> }]} />
        ) : (
          <CursorTable<OrderRow> path="/orders" rowKey={(r) => r.id} columns={[
            { header: "Order", cell: (r) => r.order_number }, { header: "Customer", cell: (r) => `${r.company} (${r.customer_number})` },
            { header: "Type", cell: (r) => r.order_type }, { header: "Status", cell: (r) => <Status value={r.status} /> },
            { header: "Total", cell: (r) => <Money value={r.total_amount} /> }, { header: "Delivered", cell: (r) => <When at={r.delivered_at} /> }]} />
        )}
      </Tabs>
    </section>
  );
}

export function Finance() {
  return (
    <section>
      <h2>Finance</h2>
      <Tabs tabs={{ invoices: "Invoices", refunds: "Refunds", credit: "Credit notes" }}>
        {(tab) => tab === "invoices" ? (
          <CursorTable<InvoiceRow> path="/finance/invoices" rowKey={(r) => r.id} columns={[
            { header: "Invoice", cell: (r) => r.invoice_number }, { header: "Customer", cell: (r) => r.company },
            { header: "Status", cell: (r) => <Status value={r.status} /> }, { header: "Total", cell: (r) => <Money value={r.total_amount} /> },
            { header: "Paid", cell: (r) => <Money value={r.amount_paid} /> }, { header: "Refunded", cell: (r) => <Money value={r.amount_refunded} /> },
            { header: "Credited", cell: (r) => <Money value={r.amount_credited} /> }, { header: "Outstanding", cell: (r) => <Money value={r.outstanding} /> },
            { header: "Reconciliation", cell: (r) => <Status value={r.reconciliation_status} /> }]} />
        ) : tab === "refunds" ? (
          <CursorTable<RefundRow> path="/finance/refunds" rowKey={(r) => r.id} empty="No refunds yet." columns={[
            { header: "Refund", cell: (r) => r.refund_number }, { header: "Invoice", cell: (r) => r.invoice_number },
            { header: "Amount", cell: (r) => <Money value={r.amount} /> }, { header: "Reason", cell: (r) => r.reason_code },
            { header: "Status", cell: (r) => <Status value={r.status} /> }, { header: "Gateway ref", cell: (r) => r.gateway_reference ?? "" },
            { header: "Failure", cell: (r) => r.failure_reason ?? "" }]} />
        ) : (
          <CursorTable<CreditNoteRow> path="/finance/credit-notes" rowKey={(r) => r.id} empty="No credit notes yet." columns={[
            { header: "Credit note", cell: (r) => r.credit_note_number }, { header: "Invoice", cell: (r) => r.invoice_number },
            { header: "Amount", cell: (r) => <Money value={r.amount} /> }, { header: "Paired refund", cell: (r) => r.refund_number ?? "—" },
            { header: "Reason", cell: (r) => r.reason_code }, { header: "Issued", cell: (r) => <When at={r.issued_at} /> }]} />
        )}
      </Tabs>
    </section>
  );
}
