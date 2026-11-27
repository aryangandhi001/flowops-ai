import { useQuery } from "@tanstack/react-query";
import { LifeBuoy, PackageCheck, Receipt, Truck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { OrderDetail, OrderRow, TicketRow } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, FilterSelect } from "../components/DataTable";
import { ErrorAlert, PageError } from "../components/errors";
import { Field, useAction } from "../components/forms";
import { Dialog, Drawer } from "../components/overlays";
import { Tabs } from "../components/Tabs";
import { Button, ButtonLink, KeyValue, LoadingRows, Money, PageHeader, StatusPill, When } from "../components/ui";
import { useAuthConfig } from "../lib/config";
import { formatDateTime, label } from "../lib/format";
import { useOpenParam, useRowByNumber } from "../lib/useOpen";

function TicketDrawer({ ticket, onClose }: { ticket: TicketRow; onClose: () => void }) {
  return (
    <Drawer open onClose={onClose} eyebrow={`Ticket ${ticket.ticket_number}`} title={ticket.subject}>
      <KeyValue items={[
        ["Status", <StatusPill value={ticket.status} />],
        ["Priority", <StatusPill value={ticket.priority} tone={ticket.priority === "high" || ticket.priority === "urgent" ? "danger" : "neutral"} />],
        ["Category", label(ticket.category)],
        ["Customer", ticket.company ? <>{ticket.company} <span className="tag">{ticket.customer_number}</span></> : ticket.customer_number ?? "—"],
        ["Order", ticket.order_number ? <Link to={`/support?tab=orders&open=${ticket.order_number}`}>{ticket.order_number}</Link> : "—"],
        ["Channel", label(ticket.channel)],
        ["Resolution", label(ticket.resolution_type)],
        ["Opened", formatDateTime(ticket.created_at)],
        ["Resolved", formatDateTime(ticket.resolved_at)],
      ]} />
      <p className="small muted">Refunds and replacements for this ticket are handled from Tasks or by describing the request; every step is recorded in Activity.</p>
    </Drawer>
  );
}

function Tickets() {
  const nav = useOpenParam();
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState<TicketRow | null>(null);
  const linked = useRowByNumber<TicketRow>("/support/tickets", selected ? null : nav.open, (r) => r.ticket_number);
  const current = selected ?? linked.data ?? null;
  const { user } = useAuth();
  return (
    <>
      <DataTable<TicketRow> label="Tickets" path="/support/tickets" params={{ status: status || undefined }} rowKey={(r) => r.id}
        searchPlaceholder="Search ticket, subject, customer or order" onRowClick={setSelected}
        filters={<FilterSelect label="Status" value={status} onChange={setStatus} options={[["", "All statuses"], ["open", "Open"], ["in_progress", "In progress"], ["pending_approval", "Pending approval"], ["escalated", "Escalated"], ["resolved", "Resolved"], ["closed", "Closed"]]} />}
        emptyTitle="No tickets yet" empty="Customer problems you log appear here."
        emptyAction={user?.permissions.includes("ticket.create") ? <ButtonLink to="/tasks?action=ticket" variant="primary" icon={LifeBuoy}>Open a ticket</ButtonLink> : undefined}
        columns={[
          { header: "Ticket", primary: true, cell: (r) => <div><div>{r.subject}</div><div className="cell-sub mono">{r.ticket_number}</div></div> },
          { header: "Customer", cell: (r) => r.company ? <div><div>{r.company}</div><div className="cell-sub">{r.customer_number}</div></div> : r.customer_number ?? "—" },
          { header: "Order", cell: (r) => r.order_number ?? "—" },
          { header: "Category", cell: (r) => label(r.category) },
          { header: "Status", cell: (r) => <StatusPill value={r.status} /> },
          { header: "Opened", cell: (r) => <When at={r.created_at} /> },
        ]} />
      {current && <TicketDrawer ticket={current} onClose={() => { setSelected(null); nav.set(null); }} />}
    </>
  );
}

/** Record the delivery date (the return window for refunds and replacements counts from it). */
function DeliverDialog({ number, open, onClose }: { number: string; open: boolean; onClose: () => void }) {
  const today = useAuthConfig().data?.business_date ?? new Date().toISOString().slice(0, 10);
  const [on, setOn] = useState(today);
  const deliver = useAction<{ delivered_on: string }>(`/orders/${number}/deliver`, {
    invalidate: ["/orders"], toastErrors: false, onDone: onClose, successTitle: () => `${number} marked delivered`,
  });
  return (
    <Dialog open={open} onClose={onClose} title={`Mark ${number} delivered`}>
      <form className="stack" onSubmit={(e: FormEvent) => { e.preventDefault(); deliver.mutate({ delivered_on: on }); }}>
        <Field label="Delivered on" error={deliver.fieldErrors.delivered_on} hint="The return window for refunds and replacements counts from this date.">
          {(id, d) => <input id={id} aria-describedby={d} type="date" value={on} max={today} onChange={(e) => setOn(e.target.value)} required />}
        </Field>
        {deliver.error && !Object.keys(deliver.fieldErrors).length ? <ErrorAlert error={deliver.error} /> : null}
        <div className="form-actions">
          <Button variant="secondary" type="button" onClick={onClose}>Cancel</Button>
          <Button type="submit" icon={PackageCheck} loading={deliver.isPending}>Mark delivered</Button>
        </div>
      </form>
    </Dialog>
  );
}

function OrderDrawer({ number, onClose }: { number: string; onClose: () => void }) {
  const { user } = useAuth();
  const [delivering, setDelivering] = useState(false);
  const q = useQuery({ queryKey: ["/orders", number], queryFn: () => api.get<OrderDetail>(`/orders/${number}`) });
  const invoice = useAction<Record<string, never>>(`/orders/${number}/invoice`, {
    invalidate: ["/orders", "/finance/invoices"], successTitle: (r) => `Invoice ${(r.result as { invoice_number?: string } | null)?.invoice_number ?? ""} created`,
  });
  const ship = useAction<Record<string, never>>(`/orders/${number}/ship`, { invalidate: ["/orders"], successTitle: () => `${number} marked shipped` });
  const o = q.data;
  const can = (p: string) => Boolean(user?.permissions.includes(p));
  const canInvoice = o && !o.invoice_number && can("invoice.generate") && o.order_type === "standard";
  const canShip = o?.status === "created" && can("order.fulfil");
  const canDeliver = o?.status === "shipped" && can("order.fulfil");
  return (
    <Drawer open onClose={onClose} eyebrow="Order" title={number} wide
      footer={canInvoice || canShip || canDeliver ? <>
        {canShip && <Button variant={canInvoice ? "secondary" : "primary"} icon={Truck} loading={ship.isPending} onClick={() => ship.mutate({})}>Mark shipped</Button>}
        {canDeliver && <Button icon={PackageCheck} onClick={() => setDelivering(true)}>Mark delivered…</Button>}
        {canInvoice && <Button icon={Receipt} loading={invoice.isPending} onClick={() => invoice.mutate({})}>Generate invoice</Button>}
      </> : undefined}>
      {canDeliver && <DeliverDialog number={number} open={delivering} onClose={() => setDelivering(false)} />}
      {q.isPending ? <LoadingRows /> : q.isError ? <PageError error={q.error} what="Order" /> : o && (
        <>
          <KeyValue items={[
            ["Customer", <>{o.company} <span className="tag">{o.customer_number}</span></>],
            ["Status", <StatusPill value={o.status} />],
            ["Type", label(o.order_type)],
            ["Quote", o.quote_number ? <Link to={`/sales?tab=quotes&open=${o.quote_number}`}>{o.quote_number}</Link> : "—"],
            ["Invoice", o.invoice_number ? <Link to={`/finance?tab=invoices&open=${o.invoice_number}`}>{o.invoice_number}</Link> : "Not invoiced yet"],
            ["Ordered", formatDateTime(o.ordered_at)],
            ["Delivered", formatDateTime(o.delivered_at)],
          ]} />
          <table className="lines">
            <thead><tr><th>Product</th><th className="right">Qty</th><th className="right">Unit price</th><th className="right">Amount</th></tr></thead>
            <tbody>{o.lines.map((l, i) => <tr key={i}><td>{l.product_name}<div className="cell-sub">{l.product_sku}</div></td><td className="right num">{l.quantity}</td><td className="right"><Money value={l.unit_price} /></td><td className="right"><Money value={l.line_total} /></td></tr>)}</tbody>
            <tfoot>
              <tr><td colSpan={3}>Subtotal</td><td className="right"><Money value={o.subtotal} /></td></tr>
              <tr><td colSpan={3}>GST</td><td className="right"><Money value={o.tax_amount} /></td></tr>
              <tr><td colSpan={3} style={{ fontSize: 15 }}>Total</td><td className="right" style={{ fontSize: 15 }}><Money value={o.total_amount} /></td></tr>
            </tfoot>
          </table>
        </>
      )}
    </Drawer>
  );
}

function Orders() {
  const nav = useOpenParam();
  const [status, setStatus] = useState("");
  return (
    <>
      <DataTable<OrderRow> label="Orders" path="/orders" params={{ status: status || undefined }} rowKey={(r) => r.id}
        searchPlaceholder="Search order, customer or company" onRowClick={(r) => nav.set(r.order_number)}
        filters={<FilterSelect label="Status" value={status} onChange={setStatus} options={[["", "All statuses"], ["created", "Created"], ["shipped", "Shipped"], ["delivered", "Delivered"], ["cancelled", "Cancelled"]]} />}
        emptyTitle="No orders yet" empty="Orders are created when a customer accepts a quote."
        columns={[
          { header: "Order", primary: true, cell: (r) => r.order_number },
          { header: "Customer", cell: (r) => <div><div>{r.company}</div><div className="cell-sub">{r.customer_number}</div></div> },
          { header: "Type", cell: (r) => label(r.order_type) },
          { header: "Status", cell: (r) => <StatusPill value={r.status} /> },
          { header: "Total", align: "right", cell: (r) => <Money value={r.total_amount} /> },
          { header: "Ordered", cell: (r) => <When at={r.ordered_at} /> },
        ]} />
      {nav.open && <OrderDrawer number={nav.open} onClose={() => nav.set(null)} />}
    </>
  );
}

export function Support() {
  const { user } = useAuth();
  return (
    <>
      <PageHeader title="Support" description="Customer tickets and the orders they are about."
        actions={user?.permissions.includes("ticket.create") && <ButtonLink to="/tasks?action=ticket" variant="primary" icon={LifeBuoy}>Open a ticket</ButtonLink>} />
      <Tabs tabs={{ tickets: "Tickets", orders: "Orders" }}>{(tab) => (tab === "tickets" ? <Tickets /> : <Orders />)}</Tabs>
    </>
  );
}
