// Sales: leads -> opportunities -> quotes -> order, each step a button where you are looking.
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, BadgeCheck, FileText, Plus, Send, Trash2, UserPlus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { LeadRow, OpportunityRow, Page, QuoteDetail, QuoteRow } from "../api/types";
import { useAuth } from "../auth";
import { DataTable, FilterSelect } from "../components/DataTable";
import { ErrorAlert, PageError } from "../components/errors";
import { Combobox, Field, useAction, type Option } from "../components/forms";
import { Drawer } from "../components/overlays";
import { Tabs } from "../components/Tabs";
import { Button, ButtonLink, KeyValue, LoadingRows, Money, PageHeader, StatusPill, When } from "../components/ui";
import { formatDate, formatMoney, label } from "../lib/format";
import { searchProducts } from "../lib/pickers";

function useCan() {
  const { user } = useAuth();
  return (p: string) => Boolean(user?.permissions.includes(p));
}

function useOpen() {
  const [params, setParams] = useSearchParams();
  return {
    open: params.get("open"),
    set(value: string | null, tab?: string) {
      const next = new URLSearchParams(params);
      if (tab) next.set("tab", tab);
      if (value) next.set("open", value); else next.delete("open");
      setParams(next, { replace: !tab });
    },
  };
}

function resultOf<T>(r: { result: unknown }): T {
  return (r.result ?? {}) as T;
}

// ---------- leads ----------

function LeadDrawer({ lead, onClose, onUpdated }: { lead: LeadRow; onClose: () => void; onUpdated: (lead: LeadRow) => void }) {
  const can = useCan();
  const nav = useOpen();
  const qualify = useAction<Record<string, never>>(`/sales/leads/${lead.id}/qualify`, {
    invalidate: ["/sales/leads"], successTitle: (r) => `Lead scored ${resultOf<{ score?: number }>(r).score ?? ""}: ${label(resultOf<{ status?: string }>(r).status)}`,
    // Stay open on the scored lead: if it qualified, "Create opportunity" is the next step.
    onDone: (r) => {
      const out = resultOf<{ score?: number; status?: string }>(r);
      onUpdated({ ...lead, status: out.status ?? lead.status, qualification_score: out.score ?? lead.qualification_score });
    },
  });
  const convert = useAction<Record<string, never>>(`/sales/leads/${lead.id}/opportunity`, {
    invalidate: ["/sales/leads", "/sales/opportunities"], successTitle: () => "Opportunity created",
    onDone: (r) => nav.set(String(resultOf<{ opportunity_id?: number }>(r).opportunity_id ?? ""), "opportunities"),
  });
  return (
    <Drawer open onClose={onClose} eyebrow="Lead" title={lead.company}
      footer={<>
        {lead.status === "new" && can("lead.qualify") && <Button icon={BadgeCheck} loading={qualify.isPending} onClick={() => qualify.mutate({})}>Score and qualify</Button>}
        {lead.status === "qualified" && can("opportunity.create") && <Button icon={ArrowRight} loading={convert.isPending} onClick={() => convert.mutate({})}>Create opportunity</Button>}
      </>}>
      <KeyValue items={[
        ["Status", <StatusPill value={lead.status} />],
        ["Product", lead.product_sku ?? "—"],
        ["Quantity", lead.quantity ?? "—"],
        ["Budget", <Money value={lead.budget_amount} />],
        ["Score", lead.qualification_score !== null ? `${lead.qualification_score} / 100` : "Not scored yet"],
        ["Source", label(lead.source)],
        ["Created", <When at={lead.created_at} exact />],
      ]} />
      {lead.status === "new" && <p className="small muted">Scoring is automatic: company, contact, product, quantity, and a budget of at least 70% of the list price each count 20 points.</p>}
    </Drawer>
  );
}

function Leads() {
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState<LeadRow | null>(null);
  const can = useCan();
  return (
    <>
      <DataTable<LeadRow> label="Leads" path="/sales/leads" params={{ status: status || undefined }} rowKey={(r) => r.id}
        searchPlaceholder="Search company or product" onRowClick={setSelected}
        filters={<FilterSelect label="Status" value={status} onChange={setStatus} options={[["", "All statuses"], ["new", "New"], ["qualified", "Qualified"], ["converted", "Converted"], ["disqualified", "Disqualified"]]} />}
        emptyTitle="No leads yet" empty="New enquiries appear here." emptyAction={can("lead.create") ? <ButtonLink to="/tasks?action=lead" variant="primary" icon={UserPlus}>Create a lead</ButtonLink> : undefined}
        columns={[
          { header: "Company", primary: true, cell: (r) => r.company },
          { header: "Product", cell: (r) => r.product_sku ? <span className="tag">{r.product_sku}</span> : "—" },
          { header: "Qty", align: "right", cell: (r) => r.quantity ?? "—" },
          { header: "Budget", align: "right", cell: (r) => <Money value={r.budget_amount} /> },
          { header: "Score", align: "right", cell: (r) => r.qualification_score ?? "—" },
          { header: "Status", cell: (r) => <StatusPill value={r.status} /> },
          { header: "Created", cell: (r) => <When at={r.created_at} /> },
        ]} />
      {selected && <LeadDrawer lead={selected} onClose={() => setSelected(null)} onUpdated={setSelected} />}
    </>
  );
}

// ---------- opportunities and the quote builder ----------

type Line = { product: Option | null; quantity: string };

function QuoteBuilder({ opportunityId, onCreated }: { opportunityId: number; onCreated: (quoteNumber: string) => void }) {
  const [lines, setLines] = useState<Line[]>([{ product: null, quantity: "1" }]);
  const [discount, setDiscount] = useState("0");
  const subtotal = lines.reduce((n, l) => n + Number(l.product?.meta?.price ?? 0) * Number(l.quantity || 0), 0);
  const discountAmount = subtotal * (Number(discount || 0) / 100);
  const create = useAction<{ lines: { product_sku: string; quantity: number }[]; discount_pct: string }>(`/sales/opportunities/${opportunityId}/quotes`, {
    invalidate: ["/sales/quotes", "/sales/opportunities"], toastErrors: false,
    successTitle: (r) => `Quote ${resultOf<{ quote_number?: string }>(r).quote_number ?? ""} drafted`,
    onDone: (r) => onCreated(resultOf<{ quote_number: string }>(r).quote_number),
  });
  const valid = lines.every((l) => l.product && Number(l.quantity) > 0);
  return (
    <section className="stack" aria-label="New quote">
      <h3>New quote</h3>
      {lines.map((l, i) => (
        <div key={i} className="row" style={{ alignItems: "flex-end", flexWrap: "nowrap" }}>
          <Field label={i === 0 ? "Product" : `Product ${i + 1}`} className="grow" >
            {(id) => <div style={{ flex: 1 }}><Combobox id={id} value={l.product} search={searchProducts} placeholder="Search the catalog…"
              onChange={(o) => setLines(lines.map((x, j) => (j === i ? { ...x, product: o } : x)))} /></div>}
          </Field>
          <Field label="Qty">
            {(id) => <input id={id} style={{ width: 88 }} inputMode="numeric" value={l.quantity}
              onChange={(e) => setLines(lines.map((x, j) => (j === i ? { ...x, quantity: e.target.value.replace(/\D/g, "") } : x)))} />}
          </Field>
          {lines.length > 1 && <Button variant="ghost" iconOnly icon={Trash2} aria-label={`Remove line ${i + 1}`} onClick={() => setLines(lines.filter((_, j) => j !== i))} />}
        </div>
      ))}
      <div className="row-between">
        <Button variant="ghost" size="sm" icon={Plus} disabled={lines.length >= 20} onClick={() => setLines([...lines, { product: null, quantity: "1" }])}>Add a line</Button>
        <label className="row small muted">Discount %
          <input className="input" style={{ width: 80, height: 32 }} inputMode="decimal" value={discount} onChange={(e) => setDiscount(e.target.value)} aria-label="Discount percent" />
        </label>
      </div>
      <table className="lines">
        <tbody>
          <tr><td>Subtotal</td><td className="right num">{formatMoney(subtotal.toFixed(2))}</td></tr>
          <tr><td>Discount</td><td className="right num">-{formatMoney(discountAmount.toFixed(2))}</td></tr>
        </tbody>
        <tfoot><tr><td>Before tax</td><td className="right num">{formatMoney((subtotal - discountAmount).toFixed(2))}</td></tr></tfoot>
      </table>
      <p className="small muted">Prices come from the catalog; GST is added when the quote is saved. Discounts above your company's auto-approval limit need a sales manager when you issue the quote.</p>
      {create.error ? <ErrorAlert error={create.error} /> : null}
      <div className="form-actions">
        <Button icon={FileText} disabled={!valid} loading={create.isPending}
          onClick={() => create.mutate({ lines: lines.map((l) => ({ product_sku: l.product!.value, quantity: Number(l.quantity) })), discount_pct: discount || "0" })}>
          Save draft quote
        </Button>
      </div>
    </section>
  );
}

function OpportunityDrawer({ opportunity, onClose }: { opportunity: OpportunityRow; onClose: () => void }) {
  const can = useCan();
  const nav = useOpen();
  const open = opportunity.stage === "prospecting" || opportunity.stage === "quoted";
  return (
    <Drawer open onClose={onClose} eyebrow="Opportunity" title={opportunity.company} wide>
      <KeyValue items={[
        ["Stage", <StatusPill value={opportunity.stage} />],
        ["Expected value", <Money value={opportunity.expected_value} />],
        ["Source", opportunity.lead_id ? "Qualified lead" : "Added directly"],
        ["Created", <When at={opportunity.created_at} exact />],
      ]} />
      {open && can("quote.create") && <><hr className="divider" /><QuoteBuilder opportunityId={opportunity.id} onCreated={(n) => nav.set(n, "quotes")} /></>}
    </Drawer>
  );
}

function Opportunities() {
  const nav = useOpen();
  const [stage, setStage] = useState("");
  const [selected, setSelected] = useState<OpportunityRow | null>(null);
  const deepLinked = useQuery({
    queryKey: ["/sales/opportunities", "open", nav.open], enabled: Boolean(nav.open) && !selected,
    queryFn: async () => (await api.get<Page<OpportunityRow>>("/sales/opportunities?limit=200")).items.find((o) => String(o.id) === nav.open) ?? null,
  });
  const current = selected ?? deepLinked.data ?? null;
  return (
    <>
      <DataTable<OpportunityRow> label="Opportunities" path="/sales/opportunities" params={{ status: stage || undefined }} rowKey={(r) => r.id}
        searchPlaceholder="Search company" onRowClick={setSelected}
        filters={<FilterSelect label="Stage" value={stage} onChange={setStage} options={[["", "All stages"], ["prospecting", "Prospecting"], ["quoted", "Quoted"], ["won", "Won"], ["lost", "Lost"]]} />}
        emptyTitle="No opportunities yet" empty="Qualified leads become opportunities."
        columns={[
          { header: "Company", primary: true, cell: (r) => r.company },
          { header: "Stage", cell: (r) => <StatusPill value={r.stage} /> },
          { header: "Expected value", align: "right", cell: (r) => <Money value={r.expected_value} /> },
          { header: "Created", cell: (r) => <When at={r.created_at} /> },
        ]} />
      {current && <OpportunityDrawer opportunity={current} onClose={() => { setSelected(null); nav.set(null); }} />}
    </>
  );
}

// ---------- quotes ----------

function QuoteDrawer({ number, onClose }: { number: string; onClose: () => void }) {
  const can = useCan();
  const navigate = useNavigate();
  const q = useQuery({ queryKey: ["/sales/quotes", number], queryFn: () => api.get<QuoteDetail>(`/sales/quotes/${number}`) });
  const issue = useAction<Record<string, never>>(`/sales/quotes/${number}/issue`, { invalidate: ["/sales/quotes", "approvals"], successTitle: () => `Quote ${number} issued` });
  const accept = useAction<Record<string, never>>(`/sales/quotes/${number}/accept`, {
    invalidate: ["/sales/quotes", "/orders", "/sales/opportunities"],
    successTitle: (r) => `Order ${resultOf<{ order_number?: string }>(r).order_number ?? ""} created`,
  });
  const quote = q.data;
  return (
    <Drawer open onClose={onClose} eyebrow="Quote" title={number} wide
      footer={quote && <>
        {quote.order_number && <Button variant="secondary" onClick={() => navigate(`/support?tab=orders&open=${quote.order_number}`)}>Open order {quote.order_number}</Button>}
        {quote.status === "draft" && can("quote.create") && <Button icon={Send} loading={issue.isPending} onClick={() => issue.mutate({})}>Issue to customer</Button>}
        {quote.status === "approved" && can("quote.accept") && <Button variant="success" icon={BadgeCheck} loading={accept.isPending} onClick={() => accept.mutate({})}>Customer accepted</Button>}
      </>}>
      {q.isPending ? <LoadingRows /> : q.isError ? <PageError error={q.error} what="Quote" /> : quote && (
        <>
          <KeyValue items={[
            ["Customer", quote.company], ["Status", <StatusPill value={quote.status} />],
            ["Revision", quote.revision], ["Valid until", formatDate(quote.valid_until)],
            ["Order", quote.order_number ? <Link to={`/support?tab=orders&open=${quote.order_number}`}>{quote.order_number}</Link> : "—"],
          ]} />
          <table className="lines">
            <thead><tr><th>Product</th><th className="right">Qty</th><th className="right">Unit price</th><th className="right">Amount</th></tr></thead>
            <tbody>
              {quote.lines.map((l, i) => (
                <tr key={i}><td>{l.product_name}<div className="cell-sub">{l.product_sku}</div></td><td className="right num">{l.quantity}</td>
                  <td className="right"><Money value={l.unit_price} /></td><td className="right"><Money value={l.line_total} /></td></tr>
              ))}
            </tbody>
            <tfoot>
              <tr><td colSpan={3}>Subtotal</td><td className="right"><Money value={quote.subtotal} /></td></tr>
              <tr><td colSpan={3}>Discount ({quote.discount_pct}%)</td><td className="right">-<Money value={quote.discount_amount} /></td></tr>
              <tr><td colSpan={3}>GST</td><td className="right"><Money value={quote.tax_amount} /></td></tr>
              <tr><td colSpan={3} style={{ fontSize: 15 }}>Total</td><td className="right" style={{ fontSize: 15 }}><Money value={quote.total} /></td></tr>
            </tfoot>
          </table>
          {quote.status === "pending_approval" && <p className="small muted">The discount is above the auto-approval limit: a sales manager decides in Approvals.</p>}
        </>
      )}
    </Drawer>
  );
}

function Quotes() {
  const nav = useOpen();
  const [status, setStatus] = useState("");
  return (
    <>
      <DataTable<QuoteRow> label="Quotes" path="/sales/quotes" params={{ status: status || undefined }} rowKey={(r) => r.id}
        searchPlaceholder="Search quote number or company" onRowClick={(r) => nav.set(r.quote_number)}
        filters={<FilterSelect label="Status" value={status} onChange={setStatus} options={[["", "All statuses"], ["draft", "Draft"], ["pending_approval", "Pending approval"], ["approved", "Approved"], ["accepted", "Accepted"], ["rejected", "Rejected"], ["expired", "Expired"]]} />}
        emptyTitle="No quotes yet" empty="Draft a quote from an opportunity."
        columns={[
          { header: "Quote", primary: true, cell: (r) => r.quote_number },
          { header: "Customer", cell: (r) => r.company },
          { header: "Status", cell: (r) => <StatusPill value={r.status} /> },
          { header: "Discount", align: "right", cell: (r) => `${Number(r.discount_pct)}%` },
          { header: "Total", align: "right", cell: (r) => <Money value={r.total} /> },
          { header: "Valid until", cell: (r) => formatDate(r.valid_until) },
        ]} />
      {nav.open && <QuoteDrawer number={nav.open} onClose={() => nav.set(null)} />}
    </>
  );
}

export function Sales() {
  const can = useCan();
  return (
    <>
      <PageHeader title="Sales" description="From enquiry to order: score leads, turn them into opportunities, quote from the catalog, and record the customer's acceptance."
        actions={can("lead.create") && <ButtonLink to="/tasks?action=lead" variant="primary" icon={UserPlus}>New lead</ButtonLink>} />
      <Tabs tabs={{ leads: "Leads", opportunities: "Opportunities", quotes: "Quotes" }}>
        {(tab) => (tab === "leads" ? <Leads /> : tab === "opportunities" ? <Opportunities /> : <Quotes />)}
      </Tabs>
    </>
  );
}
