import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Building2, Eraser, Mail, Pencil, Phone, Plus, Upload, UserPlus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { CompanyDetail, CompanyRow, ContactRow } from "../api/types";
import { useAuth } from "../auth";
import { DataTable } from "../components/DataTable";
import { ErrorAlert, PageError } from "../components/errors";
import { Field, isApiError, useAction } from "../components/forms";
import { ImportDialog } from "../components/ImportDialog";
import { Dialog, Drawer, useToast } from "../components/overlays";
import { Tabs } from "../components/Tabs";
import { Button, Card, EmptyState, KeyValue, LoadingRows, Money, PageHeader, StatusPill, When } from "../components/ui";
import { formatDate, label } from "../lib/format";

const TEMPLATE = [
  "company_name,domain,industry,contact_name,contact_email,contact_phone,contact_title,customer,payment_terms_days",
  "Narmada Agro Exports,narmadaagro.in,Agriculture,Ravi Patel,ravi@narmadaagro.in,+91 98250 00000,Owner,yes,30",
  "Narmada Agro Exports,,,Asha Patel,asha@narmadaagro.in,,Accounts,,",
  "Kaveri Textiles,kaveritextiles.in,Textiles,Meera Iyer,meera@kaveritextiles.in,,Purchase head,no,",
].join("\n") + "\n";

function useCan() {
  const { user } = useAuth();
  return (p: string) => Boolean(user?.permissions.includes(p));
}

function CompanyForm({ company, onClose }: { company?: CompanyRow; onClose: (id?: number) => void }) {
  const [name, setName] = useState(company?.name ?? "");
  const [domain, setDomain] = useState(company?.domain ?? "");
  const [industry, setIndustry] = useState(company?.industry ?? "");
  const [allowSimilar, setAllowSimilar] = useState(false);
  const create = useAction<Record<string, unknown>>("/companies", {
    invalidate: ["/companies"], toastErrors: false, successTitle: () => `${name} added`,
    onDone: (r) => onClose((r.result as { company_id?: number } | null)?.company_id),
  });
  const update = useAction<Record<string, unknown>>(`/companies/${company?.id ?? 0}`, { method: "patch", invalidate: ["/companies"], toastErrors: false, successTitle: () => "Company updated", onDone: () => onClose() });
  const action = company ? update : create;
  const similar = isApiError(create.error, 409) && create.error.code === "POSSIBLE_DUPLICATE";
  function submit() {
    if (company) {
      const changes: Record<string, string> = {};
      if (name !== company.name) changes.name = name.trim();
      if (domain && domain !== company.domain) changes.domain = domain.trim();
      if (industry && industry !== company.industry) changes.industry = industry.trim();
      update.mutate(changes);
    } else {
      create.mutate({ name: name.trim(), ...(domain.trim() ? { domain: domain.trim() } : {}), ...(industry.trim() ? { industry: industry.trim() } : {}), allow_similar: allowSimilar });
    }
  }
  return (
    <Drawer open onClose={() => onClose()} eyebrow="Customers" title={company ? `Edit ${company.name}` : "Add a company"}
      footer={<><Button variant="secondary" onClick={() => onClose()}>Cancel</Button><Button type="submit" form="company-form" loading={action.isPending}>{company ? "Save" : "Add company"}</Button></>}>
      <form id="company-form" className="stack" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <Field label="Company name" error={action.fieldErrors.name}>
          {(id, d) => <input id={id} aria-describedby={d} value={name} onChange={(e) => setName(e.target.value)} required minLength={2} maxLength={200} />}
        </Field>
        <div className="form-grid">
          <Field label="Website domain" optional error={action.fieldErrors.domain} hint="e.g. kaveritextiles.in">
            {(id, d) => <input id={id} aria-describedby={d} value={domain} onChange={(e) => setDomain(e.target.value)} />}
          </Field>
          <Field label="Industry" optional>
            {(id) => <input id={id} value={industry} onChange={(e) => setIndustry(e.target.value)} maxLength={80} />}
          </Field>
        </div>
        {action.error ? <ErrorAlert error={action.error} /> : null}
        {similar && (
          <label className="checkbox"><input type="checkbox" checked={allowSimilar} onChange={(e) => setAllowSimilar(e.target.checked)} />I checked: this is a different company</label>
        )}
      </form>
    </Drawer>
  );
}

export function Customers() {
  const can = useCan();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [scope, setScope] = useState<"customers" | "all">("all");
  const [importing, setImporting] = useState(false);
  const manage = can("customer.manage");
  return (
    <>
      <PageHeader title="Customers" description="Companies you sell to and support: contacts, payment terms, and their quotes, orders, invoices and tickets."
        actions={manage && <>
          <Button variant="secondary" icon={Upload} onClick={() => setImporting(true)}>Import</Button>
          <Button icon={Plus} onClick={() => setParams({ new: "1" })}>Add company</Button>
        </>} />
      <DataTable<CompanyRow> label="Companies" path="/companies" params={{ customers_only: scope === "customers" ? true : undefined }}
        rowKey={(r) => r.id} searchPlaceholder="Search name, domain or customer number" onRowClick={(r) => navigate(`/customers/${r.id}`)}
        filters={<div className="segmented" role="group" aria-label="Show">
          <button type="button" aria-pressed={scope === "all"} onClick={() => setScope("all")}>All companies</button>
          <button type="button" aria-pressed={scope === "customers"} onClick={() => setScope("customers")}>Customers</button>
        </div>}
        emptyTitle="No companies yet" empty="Add your customers one by one, or import your customer list from a spreadsheet."
        emptyAction={manage ? <div className="row"><Button icon={Plus} onClick={() => setParams({ new: "1" })}>Add company</Button><Button variant="secondary" icon={Upload} onClick={() => setImporting(true)}>Import a spreadsheet</Button></div> : undefined}
        columns={[
          { header: "Company", primary: true, cell: (r) => <div><div>{r.name}</div>{r.domain && <div className="cell-sub">{r.domain}</div>}</div> },
          { header: "Customer", cell: (r) => (r.customer_number ? <span className="tag">{r.customer_number}</span> : <span className="subtle">Prospect</span>) },
          { header: "Terms", cell: (r) => (r.payment_terms_days !== null ? `${r.payment_terms_days} days` : "—") },
          { header: "Credit", cell: (r) => (r.credit_hold ? <StatusPill value="blocked" >On hold</StatusPill> : r.customer_number ? <StatusPill value="active">OK</StatusPill> : "—") },
          { header: "Industry", cell: (r) => r.industry ?? "—" },
          { header: "Contacts", align: "right", cell: (r) => r.contact_count },
        ]} />
      {params.get("new") === "1" && manage && (
        <CompanyForm onClose={(id) => { setParams({}, { replace: true }); if (id) navigate(`/customers/${id}`); }} />
      )}
      <ImportDialog open={importing} onClose={() => setImporting(false)} kind="companies" title="Import customers and companies"
        template={TEMPLATE} templateName="flowops-customers-template.csv" invalidate={["/companies"]} allowSimilarOption
        help="One row per contact person. Rows with the same company name belong to one company. Set customer to yes to create the billing record; payment_terms_days is 0, 15, 30, 45 or 60. Existing companies are matched by name or domain and only get the new contacts." />
    </>
  );
}

// ---------- company page ----------

function ContactForm({ companyId, contact, onClose }: { companyId: number; contact?: ContactRow; onClose: () => void }) {
  const [full_name, setName] = useState(contact?.full_name ?? "");
  const [email, setEmail] = useState(contact?.email ?? "");
  const [phone, setPhone] = useState(contact?.phone ?? "");
  const [title, setTitle] = useState(contact?.title ?? "");
  const opts = { invalidate: ["/companies"], toastErrors: false, onDone: onClose } as const;
  const create = useAction<Record<string, string>>(`/companies/${companyId}/contacts`, { ...opts, successTitle: () => `${full_name} added` });
  const update = useAction<Record<string, string>>(`/contacts/${contact?.id ?? 0}`, { ...opts, method: "patch", successTitle: () => "Contact updated" });
  const action = contact ? update : create;
  function submit() {
    const body = Object.fromEntries(Object.entries({ full_name, email, phone, title }).map(([k, v]) => [k, v.trim()]).filter(([, v]) => v));
    if (contact) {
      update.mutate(Object.fromEntries(Object.entries(body).filter(([k, v]) => v !== (contact as Record<string, unknown>)[k])) as Record<string, string>);
    } else create.mutate(body);
  }
  return (
    <Drawer open onClose={onClose} eyebrow="Contact" title={contact ? `Edit ${contact.full_name}` : "Add a contact"}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="contact-form" loading={action.isPending}>Save</Button></>}>
      <form id="contact-form" className="stack" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <Field label="Full name" error={action.fieldErrors.full_name}>{(id) => <input id={id} value={full_name} onChange={(e) => setName(e.target.value)} required minLength={2} />}</Field>
        <Field label="Email" error={action.fieldErrors.email}>{(id) => <input id={id} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />}</Field>
        <div className="form-grid">
          <Field label="Phone" optional>{(id) => <input id={id} type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />}</Field>
          <Field label="Title" optional>{(id) => <input id={id} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>
        </div>
        {action.error ? <ErrorAlert error={action.error} /> : null}
      </form>
    </Drawer>
  );
}

function TermsForm({ company, onClose }: { company: CompanyDetail; onClose: () => void }) {
  const can = useCan();
  const existing = company.customer;
  const [terms, setTerms] = useState(String(existing?.payment_terms_days ?? 30));
  const [hold, setHold] = useState(existing?.credit_hold ?? false);
  const [billing, setBilling] = useState(String(existing?.billing_contact_id ?? company.contacts[0]?.id ?? ""));
  const opts = { invalidate: ["/companies"], toastErrors: false, onDone: onClose } as const;
  const create = useAction<Record<string, unknown>>(`/companies/${company.id}/customer`, { ...opts, successTitle: (r) => `${company.name} is now customer ${(r.result as { customer_number?: string } | null)?.customer_number ?? ""}` });
  const update = useAction<Record<string, unknown>>(`/customers/${existing?.customer_number ?? ""}`, { ...opts, method: "patch", successTitle: () => "Customer updated" });
  const action = existing ? update : create;
  const credit = can("customer.credit");
  function submit() {
    if (existing) {
      const changes: Record<string, unknown> = {};
      if (Number(terms) !== existing.payment_terms_days) changes.payment_terms_days = Number(terms);
      if (hold !== existing.credit_hold) changes.credit_hold = hold;
      if (billing && Number(billing) !== existing.billing_contact_id) changes.billing_contact_id = Number(billing);
      update.mutate(changes);
    } else {
      create.mutate({ payment_terms_days: Number(terms), ...(billing ? { billing_contact_id: Number(billing) } : {}) });
    }
  }
  return (
    <Drawer open onClose={onClose} eyebrow="Billing" title={existing ? "Payment terms" : `Make ${company.name} a customer`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="terms-form" loading={action.isPending}>Save</Button></>}>
      <form id="terms-form" className="stack" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <Field label="Payment terms" hint={credit ? undefined : "Terms other than the default (30 days) need a finance manager."}>
          {(id, d) => (
            <select id={id} aria-describedby={d} value={terms} onChange={(e) => setTerms(e.target.value)} disabled={Boolean(existing) && !credit}>
              {[0, 15, 30, 45, 60].map((t) => <option key={t} value={t}>{t === 0 ? "Due on receipt" : `${t} days`}</option>)}
            </select>
          )}
        </Field>
        <Field label="Billing contact" optional>
          {(id) => (
            <select id={id} value={billing} onChange={(e) => setBilling(e.target.value)}>
              <option value="">None</option>
              {company.contacts.map((c) => <option key={c.id} value={c.id}>{c.full_name} ({c.email})</option>)}
            </select>
          )}
        </Field>
        {existing && credit && <label className="checkbox"><input type="checkbox" checked={hold} onChange={(e) => setHold(e.target.checked)} />Credit hold (block new orders)</label>}
        {action.error ? <ErrorAlert error={action.error} /> : null}
      </form>
    </Drawer>
  );
}

/** Erase a contact's personal data on request (admins; DPDP). Irreversible, so the name must be
 *  typed and a reason given; the server writes the audit row. */
export function EraseContact({ contact, companyId, onClose }: { contact: ContactRow; companyId: string; onClose: () => void }) {
  const client = useQueryClient();
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [typed, setTyped] = useState("");
  const erase = useMutation({
    mutationFn: () => api.post(`/contacts/${contact.id}/erase`, { reason, confirm_name: typed }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["/companies", companyId] });
      toast.push({ kind: "success", title: "Personal data erased", body: "Their name, email and phone are gone from FlowOps, including old messages and run records." });
      onClose();
    },
  });
  const matches = typed.trim().replace(/\s+/g, " ").toLowerCase() === contact.full_name.trim().replace(/\s+/g, " ").toLowerCase();
  return (
    <Dialog open onClose={onClose} title={`Erase ${contact.full_name}'s personal data?`}>
      <form className="stack" style={{ marginTop: 16 }} aria-label="Erase personal data" onSubmit={(e) => { e.preventDefault(); erase.mutate(); }}>
        <p className="small">This replaces their name, email and phone everywhere in FlowOps (tickets, messages, run records, emails) with "[erased]". It cannot be undone. Orders, invoices and payments stay, as the law requires.</p>
        <Field label="Why" hint="For example the customer's request and its reference.">
          {(id, d) => <textarea id={id} aria-describedby={d} rows={2} minLength={5} maxLength={500} required value={reason} onChange={(e) => setReason(e.target.value)} />}
        </Field>
        <Field label={`Type "${contact.full_name}" to confirm`}>
          {(id) => <input id={id} autoComplete="off" required value={typed} onChange={(e) => setTyped(e.target.value)} />}
        </Field>
        {erase.isError && <ErrorAlert error={erase.error} />}
        <div className="form-actions">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="danger" loading={erase.isPending} disabled={!matches || reason.trim().length < 5}>Erase personal data</Button>
        </div>
      </form>
    </Dialog>
  );
}

export function CompanyPage() {
  const { companyId = "" } = useParams();
  const can = useCan();
  const navigate = useNavigate();
  const [editing, setEditing] = useState<"company" | "terms" | "contact" | null>(null);
  const [contact, setContact] = useState<ContactRow | undefined>(undefined);
  const [erasing, setErasing] = useState<ContactRow | null>(null);
  const q = useQuery({ queryKey: ["/companies", companyId], queryFn: () => api.get<CompanyDetail>(`/companies/${companyId}`) });
  if (q.isPending) return <LoadingRows rows={8} label="Loading the company" />;
  if (q.isError) return <PageError error={q.error} onRetry={() => void q.refetch()} what="Company" />;
  const c = q.data;
  const manage = can("customer.manage");
  return (
    <>
      <PageHeader breadcrumb={<Link to="/customers"><ArrowLeft size={14} style={{ verticalAlign: -2 }} /> Customers</Link>}
        title={<span className="row" style={{ gap: 12 }}><span className="item-icon brand" style={{ width: 40, height: 40 }}><Building2 aria-hidden="true" /></span>{c.name}</span>}
        description={[c.customer_number ? `Customer ${c.customer_number}` : "Prospect", c.industry, c.domain].filter(Boolean).join(" · ")}
        actions={<>
          {manage && <Button variant="secondary" icon={Pencil} onClick={() => setEditing("company")}>Edit</Button>}
          {can("lead.create") && <Button variant="secondary" onClick={() => navigate("/tasks?action=lead")}>New lead</Button>}
          {can("ticket.create") && c.customer_number && <Button onClick={() => navigate("/tasks?action=ticket")}>Open ticket</Button>}
        </>} />
      <div className="grid-2" style={{ gridTemplateColumns: "minmax(0, 1fr) minmax(0, 2fr)", alignItems: "start" }}>
        <div className="stack">
          <Card title="Billing" actions={manage && <Button size="sm" variant="ghost" onClick={() => setEditing("terms")}>{c.customer ? "Change" : "Make customer"}</Button>}>
            {c.customer ? (
              <KeyValue items={[
                ["Customer no.", <span className="tag">{c.customer.customer_number}</span>],
                ["Payment terms", c.customer.payment_terms_days === 0 ? "Due on receipt" : `${c.customer.payment_terms_days} days`],
                ["Credit", c.customer.credit_hold ? <StatusPill value="blocked">On hold</StatusPill> : <StatusPill value="active">OK</StatusPill>],
                ["Billing contact", c.contacts.find((x) => x.id === c.customer?.billing_contact_id)?.full_name ?? "—"],
              ]} />
            ) : <p className="muted small">Not a customer yet. The first accepted quote makes it one, or set it up here.</p>}
          </Card>
          <Card title="Contacts" bodyless actions={manage && <Button size="sm" variant="ghost" icon={UserPlus} onClick={() => { setContact(undefined); setEditing("contact"); }}>Add</Button>}>
            {c.contacts.length === 0 ? <EmptyState title="No contacts">Add the people you deal with.</EmptyState> : (
              <ul className="list">
                {c.contacts.map((p) => p.erased_at ? (
                  <li key={p.id} className="list-item">
                    <div className="grow">
                      <div className="title muted">{p.full_name}</div>
                      <div className="meta">Personal data erased <When at={p.erased_at} /></div>
                    </div>
                    <StatusPill tone="neutral">Erased</StatusPill>
                  </li>
                ) : (
                  <li key={p.id} className="list-item">
                    <div className="grow">
                      <div className="title">{p.full_name}{p.title && <span className="muted small"> · {p.title}</span>}</div>
                      <div className="meta row" style={{ gap: 12 }}><span className="nowrap-inline"><Mail size={12} /> {p.email}</span>{p.phone && <span className="nowrap-inline"><Phone size={12} /> {p.phone}</span>}</div>
                    </div>
                    {manage && <Button size="sm" variant="ghost" iconOnly icon={Pencil} aria-label={`Edit ${p.full_name}`} onClick={() => { setContact(p); setEditing("contact"); }} />}
                    {can("user.manage") && <Button size="sm" variant="ghost" iconOnly icon={Eraser} aria-label={`Erase ${p.full_name}'s personal data`} onClick={() => setErasing(p)} />}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
        <Card bodyless title="History">
          <div style={{ padding: "0 20px" }}>
            <Tabs param="history" tabs={{ quotes: `Quotes (${c.quotes.length})`, orders: `Orders (${c.orders.length})`, invoices: `Invoices (${c.invoices.length})`, tickets: `Tickets (${c.tickets.length})`, leads: `Leads (${c.leads.length})` }}>
              {(tab) => {
                const rows: { key: string; title: string; meta: string; status: string; amount?: string; href: string }[] =
                  tab === "quotes" ? c.quotes.map((x) => ({ key: x.quote_number, title: x.quote_number, meta: `valid until ${formatDate(x.valid_until)}`, status: x.status, amount: x.total, href: `/sales?tab=quotes&open=${x.quote_number}` }))
                  : tab === "orders" ? c.orders.map((x) => ({ key: x.order_number, title: x.order_number, meta: label(x.order_type), status: x.status, amount: x.total_amount, href: `/support?tab=orders&open=${x.order_number}` }))
                  : tab === "invoices" ? c.invoices.map((x) => ({ key: x.invoice_number, title: x.invoice_number, meta: `due ${formatDate(x.due_date)}`, status: x.status, amount: x.total_amount, href: `/finance?tab=invoices&open=${x.invoice_number}` }))
                  : tab === "tickets" ? c.tickets.map((x) => ({ key: x.ticket_number, title: `${x.ticket_number} · ${x.subject}`, meta: label(x.channel), status: x.status, href: `/support?tab=tickets&open=${x.ticket_number}` }))
                  : c.leads.map((x) => ({ key: String(x.id), title: x.product_sku ?? "Lead", meta: label(x.source), status: x.status, amount: x.budget_amount ?? undefined, href: "/sales?tab=leads" }));
                return rows.length === 0 ? <EmptyState title={`No ${tab} yet`} /> : (
                  <ul className="list" style={{ margin: "0 -20px" }}>
                    {rows.map((r) => (
                      <li key={r.key} className="list-item">
                        <div className="grow"><Link to={r.href} className="title">{r.title}</Link><div className="meta">{r.meta}</div></div>
                        {r.amount && <Money value={r.amount} />}
                        <StatusPill value={r.status} />
                      </li>
                    ))}
                  </ul>
                );
              }}
            </Tabs>
          </div>
          <div className="card-footer small muted">Added <When at={c.created_at} /> · showing the latest 10 of each</div>
        </Card>
      </div>
      {editing === "company" && <CompanyForm company={c} onClose={() => setEditing(null)} />}
      {editing === "terms" && <TermsForm company={c} onClose={() => setEditing(null)} />}
      {editing === "contact" && <ContactForm companyId={c.id} contact={contact} onClose={() => setEditing(null)} />}
      {erasing && <EraseContact contact={erasing} companyId={companyId} onClose={() => setErasing(null)} />}
    </>
  );
}
